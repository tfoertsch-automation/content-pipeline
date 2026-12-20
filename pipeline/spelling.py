"""Rechtschreib-Agent: prüft alle Texte, die Zuschauer sehen oder hören, in DE und EN.

Geprüft werden Sprechtext, Einblendungen (Überschriften), Listen/Tafeln, Titel, Beschreibung und Hashtags.
Ablauf: LanguageTool (frei, ohne Schlüssel) liefert Hinweise, die KI entscheidet und korrigiert. Korrekturen werden
nur übernommen, wenn sie wirklich Schreibweise, Zeichensetzung oder Grammatik betreffen (kleine Änderung) –
nie den Inhalt. Fachbegriffe, Produktnamen, CVE-Nummern und Versionen bleiben unangetastet."""
from __future__ import annotations

import difflib
import json
import re
import urllib.parse
import urllib.request

from . import llm

LT_URL = "https://api.languagetool.org/v2/check"


def _fields(script: dict) -> list[tuple[list, str]]:
    """(Pfad, Text) aller sichtbaren/hörbaren Texte."""
    out = [(["title"], script.get("title", "")), (["description"], script.get("description", ""))]
    for i, sc in enumerate(script.get("scenes", [])):
        if sc.get("visual") == "cta":
            continue
        out.append((["scenes", i, "text"], sc.get("text", "")))
        out.append((["scenes", i, "keyword"], sc.get("keyword", "")))
        if sc.get("list_title"):
            out.append((["scenes", i, "list_title"], sc["list_title"]))
        for j, it in enumerate(sc.get("items") or []):
            if isinstance(it, str):
                out.append((["scenes", i, "items", j], it))
        for j, st in enumerate(sc.get("steps") or []):
            if isinstance(st, str):
                out.append((["scenes", i, "steps", j], st))
    for j, m in enumerate(script.get("mitigations") or []):
        if isinstance(m, str):
            out.append((["mitigations", j], m))
    return [(p, t) for p, t in out if isinstance(t, str) and t.strip()]


def _get(obj, path):
    for k in path:
        obj = obj[k]
    return obj


def _set(obj, path, val):
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = val


def _languagetool(text: str, lang: str) -> list[str]:
    try:
        data = urllib.parse.urlencode({"text": text[:15000], "language": "de-DE" if lang == "de" else "en-US",
                                       "level": "default"}).encode()
        with urllib.request.urlopen(urllib.request.Request(LT_URL, data=data), timeout=25) as r:
            res = json.loads(r.read())
        hints = []
        for m in res.get("matches", [])[:40]:
            frag = text[m["offset"]:m["offset"] + m["length"]]
            sug = ", ".join(x["value"] for x in m.get("replacements", [])[:3])
            hints.append(f"„{frag}“: {m.get('message', '')}" + (f" → {sug}" if sug else ""))
        return hints
    except Exception:  # noqa: BLE001 - LanguageTool ist nur eine Hilfe
        return []


def _small_change(a: str, b: str) -> bool:
    """Nur echte Rechtschreib-/Zeichensetzungs-Korrekturen zulassen, keine Umformulierungen."""
    if a == b or not b.strip():
        return False
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    nums = lambda s: re.findall(r"\d[\d.,]*", s)  # noqa: E731 - Zahlen, Versionen, CVEs dürfen sich nie ändern
    return ratio >= 0.85 and nums(a) == nums(b)


def check(de: dict, en: dict, log=print) -> list[str]:
    """Darf die Produktion nie abbrechen: bei jedem unerwarteten Fehler wird nur protokolliert."""
    try:
        return _check(de, en, log)
    except Exception as e:  # noqa: BLE001
        log(f"Rechtschreib-Agent übersprungen: {type(e).__name__}: {str(e)[:120]}")
        return []


def _check(de: dict, en: dict, log=print) -> list[str]:
    notes: list[str] = []
    for lang, script in (("de", de), ("en", en)):
        fields = _fields(script)
        if not fields:
            continue
        joined = "\n".join(t for _, t in fields)
        hints = _languagetool(joined, lang)
        items = [{"id": n, "text": t} for n, (_, t) in enumerate(fields)]
        prompt = f"""Du bist Korrektor:in für {'Deutsch (neue deutsche Rechtschreibung, Duden)' if lang == 'de' else 'Englisch (US)'}.
Prüfe jeden Text auf Rechtschreibung, Grammatik, Zeichensetzung, Groß-/Kleinschreibung und Bindestriche
(z. B. "Security-Bugs", "Cybersecurity-Themen"). Ändere NICHTS am Inhalt, an Wortwahl oder Stil, nichts an
Produktnamen, Fachbegriffen, CVE-Nummern, Versionen, Zahlen, Hashtags oder URLs. Überschriften dürfen kurz bleiben.
Hinweise von LanguageTool (können auch falsch sein, z. B. bei Fachbegriffen): {json.dumps(hints, ensure_ascii=False)}
TEXTE: {json.dumps(items, ensure_ascii=False)}
Antworte als JSON: {{"fixes": [{{"id": 0, "new": "vollständig korrigierter Text", "why": "kurz"}}]}} – nur Texte mit Fehlern."""
        try:
            data, _ = llm.generate_json(prompt)
        except Exception as e:  # noqa: BLE001
            log(f"Rechtschreib-Agent {lang.upper()} nicht erreichbar: {llm.redact(str(e))[:120]}")
            continue
        fixes = data if isinstance(data, list) else (data.get("fixes") or []) if isinstance(data, dict) else []
        for fx in fixes:
            if not isinstance(fx, dict):
                continue
            i, new = fx.get("id"), (fx.get("new") or "").strip()
            if not isinstance(i, int) or not 0 <= i < len(fields):
                continue
            path, old = fields[i]
            if _get(script, path) != old or not _small_change(old, new):
                continue
            _set(script, path, new)
            notes.append(f"{lang.upper()} Rechtschreibung: „{old[:60]}“ → „{new[:60]}“")
    # einfache Prüfungen ohne KI: doppelte Leerzeichen, doppelte Wörter
    for lang, script in (("de", de), ("en", en)):
        for path, t in _fields(script):
            t2 = re.sub(r"\b(\w{4,}) \1\b", r"\1", re.sub(r" {2,}", " ", t))
            if t2 != t:
                _set(script, path, t2)
                notes.append(f"{lang.upper()} doppeltes Wort/Leerzeichen entfernt: „{t2[:50]}“")
    log("Rechtschreibung: " + (f"{len(notes)} Korrektur(en)" if notes else "keine Fehler gefunden"))
    return notes
