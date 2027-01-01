"""Text-Redakteur: bringt jedes Skript auf das Niveau eines erfahrenen Web-Redakteurs, bevor es in den Faktencheck geht.

Kette: Skript-Autor → Qualitätsrunden (Laien/Viralität) → TEXT-REDAKTEUR → Faktencheck → Szenenbild/Marke →
Übersetzung → Überschriften → Rechtschreibung → Schluss-Frage → Clip-Agent.

Er schreibt nur die Formulierungen neu (Szenen, Grafik-Typen, Listenpunkte bleiben erhalten), erfindet keine Fakten
und lernt selbstständig dazu: aus jedem Text-Feedback des Nutzers und aus Mängeln, die nach ihm noch gefunden
werden, entstehen Lektionen (state/editor_lessons.json), die er bei jedem weiteren Skript anwendet."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import llm
from .brand import length_text

FILE = Path(__file__).resolve().parent.parent / "state" / "editor_lessons.json"
MAX_LESSONS = 25

CRAFT = """Du bist leitender Web-Redakteur (Online-Ressort, Schwerpunkt Verbraucher & Digitales) und redigierst den
Sprechtext eines 30–50-Sekunden-Hochkant-Videos für Laien. Dein Maßstab: Spiegel Online, heise tipps, Quarks.
HANDWERK:
- Jeder Satz trägt genau EINE Information; max. 14 Wörter; Verben statt Substantive (kein Nominalstil, keine
  Behördensprache: „als Reaktion“, „im Fokus“, „erfolgen“, „hinsichtlich“, „vorerst“ raus).
- Konkret statt abstrakt: wer tut was womit, was heißt das für „dich“ (Lampe, Konto, Haustür) – keine leeren Formeln
  („handle jetzt“, „sei vorsichtig“, „behalte die Kontrolle“) ohne konkrete Handlung.
- Roter Faden: jede Szene knüpft an die vorige an (deshalb, aber, genau hier, und dann) – keine losen Einzelsätze.
- Der Hook ist ein vollständiger, verständlicher Satz mit konkretem Bild und Folge – keine kryptischen Kurzsätze
  („Dann sind deine Lampen offen“ ist unklar).
- Korrekt und vorsichtig: nur Fakten aus Skript/Quellen, nichts dazuerfinden, keine falschen Gewissheiten
  („lokal ist sicher“ → „lokal ist schwerer angreifbar“); Zahlen/Jahre/Firmen nur, wenn belegt.
- „Echter Vorfall mit Jahr“ heißt: ein datiertes Ereignis aus den Quellen (Kampagne, Angriff, Behördenmeldung) mit
  Wer/Was/Wie viele. NIE eine Jahreszahl nur „hörbar einbauen“ (kein „bereits im Jahr <aktuelles Jahr>“, kein
  Katalogeintrag wie „MITRE T1557 beschrieb …“ als Vorfall). Steht kein datierter Vorfall in den Quellen, Szene lassen.
- Bleib beim gewählten Thema/Titel; ein Beispiel darf es illustrieren, aber nicht ersetzen.
- Tonalität: freundlich, klar, leicht umgangssprachlich, per du, kein Clickbait-Geschrei, keine Ausrufezeichen-Ketten.
- Aufzählungen: die Punkte in „items/steps/columns“ müssen wörtlich (Wortstamm) im gesprochenen Text vorkommen.
- GELANGWEILTER-ZUSCHAUER-TEST (Pflicht, vor dem Redigieren): Lies den Text als gelangweilter Zuschauer, der beim
  kleinsten Leerlauf wegwischt. Markiere jede Stelle, an der du wegwischen würdest (Floskel, Wiederholung, Vorrede,
  Pointe zu spät, unklarer Fachbegriff) und schreib genau diese Stellen neu.
- ZUSCHAUERFRAGE VORWEGNEHMEN: Welche naheliegende Frage käme sofort in den Kommentaren (z. B. „Und ältere Geräte?“,
  „Bin ich betroffen?“)? Wenn die Quellen sie beantworten, kurz mit beantworten."""


def lessons() -> list[str]:
    try:
        return [x["text"] for x in json.loads(FILE.read_text()).get("lessons", [])][:MAX_LESSONS]
    except Exception:  # noqa: BLE001
        return []


def _save_lessons(items: list[dict]) -> None:
    FILE.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(), "lessons": items[:MAX_LESSONS]},
                               ensure_ascii=False, indent=1))


def learn(signal: str, source: str, log=print) -> None:
    """Aus Feedback/Mängeln eine dauerhafte Lektion ableiten und mit den vorhandenen zusammenführen."""
    if not signal or len(signal.strip()) < 8:
        return
    try:
        cur = json.loads(FILE.read_text()).get("lessons", []) if FILE.exists() else []
    except Exception:  # noqa: BLE001
        cur = []
    try:
        d, _ = llm.generate_json(
            f"{CRAFT}\nBisherige Lektionen: {json.dumps([c['text'] for c in cur], ensure_ascii=False)}\n"
            f"Neues Signal ({source}): {signal[:1500]}\n"
            "Leite daraus 0–2 allgemeingültige, konkrete Schreib-Lektionen ab, die auch für künftige Videos gelten "
            "(keine Einzelfall-Korrektur, max. 20 Wörter). Führe sie mit den bisherigen zusammen (Dubletten verschmelzen, "
            "Wichtigstes zuerst, max. 25). Betrifft das Signal nicht die Textqualität, gib die bisherigen unverändert zurück. "
            'JSON {"lessons": ["..."]}')
        new = [str(x).strip() for x in (d.get("lessons") or []) if str(x).strip()]
        if new:
            old = {c["text"]: c for c in cur}
            _save_lessons([old.get(t, {"text": t, "since": datetime.now(timezone.utc).date().isoformat(), "source": source})
                           for t in new])
            log(f"Text-Redakteur: Lektionen aktualisiert ({len(new)})")
    except Exception as e:  # noqa: BLE001
        log(f"Text-Redakteur: Lernen übersprungen: {llm.redact(str(e))[:100]}")


def _score(v) -> int:
    try:
        x = float(v)
    except Exception:  # noqa: BLE001
        return 0
    while x > 10:
        x /= 10
    return int(round(x))


def polish(script: dict, explain: bool, topic_title: str, sources_text: str, loop: bool, log=print,
           open_points: list | None = None, fact_notes: list | None = None, passes: int = 2,
           target_words: tuple[int, int] | None = None) -> dict:
    """Redigiert das Skript in bis zu 2 Durchgängen (zweiter nur, wenn er sich selbst unter 9/10 bewertet);
    gibt es unverändert zurück, wenn eine Überarbeitung Struktur oder Inhalt verletzt."""
    cur, first = script, None
    for n in range(passes):
        new = _pass(cur, explain, topic_title, sources_text, loop, log, open_points if n == 0 else None, fact_notes,
                    target_words)
        if new is cur:
            break
        first = first if first is not None else (new.get("editor") or {}).get("vorher")
        cur = new
        if _score((cur.get("editor") or {}).get("nachher")) >= 9:
            break
    if cur is not script and first is not None:
        cur["editor"]["vorher"] = _score(first)
        cur["editor"]["nachher"] = _score(cur["editor"].get("nachher"))
    return cur


def _pass(script: dict, explain: bool, topic_title: str, sources_text: str, loop: bool, log=print,
          open_points: list | None = None, fact_notes: list | None = None,
          target_words: tuple[int, int] | None = None) -> dict:
    scenes = script.get("scenes") or []
    if not scenes:
        return script
    keep = ("text", "keyword", "items", "steps", "columns", "list_title", "lines")
    view = [{"i": i, "visual": s.get("visual", "mascot"), **{k: s[k] for k in keep if s.get(k)}} for i, s in enumerate(scenes)]
    les = lessons()
    from . import vorbild
    prompt = f"""{CRAFT}
{vorbild.lessons_text(15)}
{"GELERNTE LEKTIONEN (aus früherem Feedback – unbedingt anwenden):" + chr(10) + chr(10).join("- " + x for x in les) if les else ""}
FORMAT: {"Erklärvideo (" + length_text("explain") + ")" if explain else "Bug des Tages (" + length_text("threat") + ")"} – kürzer ist besser als länger, jede Szene ohne neue Information fliegt raus. Zahlen zählen gesprochen mehrfach (Versionsnummer „9.3.2“ ≈ 5 Wörter, Jahreszahl ≈ 2).
GEWÄHLTES THEMA: {topic_title}
{"SCHLEIFEN-ENDE: der letzte Satz bricht so ab, dass der ERSTE Satz ihn grammatisch und inhaltlich fortsetzt – lies "
 "beide hintereinander laut; kein Slogan, keine Verabschiedung." if loop else ""}
{"NOCH OFFENE PUNKTE DER REDAKTIONSRUNDEN (mit erledigen): " + "; ".join(open_points) if open_points else ""}
{"FAKTENCHECK (nur belegte Aussagen behalten, Unbelegtes weglassen oder vorsichtig formulieren): " + "; ".join(fact_notes) if fact_notes else ""}
NIE übertreiben: Folgen nur so groß darstellen, wie die Quellen sie belegen (geleakte E-Mail-Adressen ≠ „dein Zuhause ist offen“).
Überschriften („keyword“, 1–4 Wörter) müssen zum Satz passen und dürfen nichts Falsches behaupten.
QUELLEN (nur daraus belegen): {sources_text[:6000]}
SKRIPT (Szenen mit Grafik-Typ; Grafik-Typen, Szenenzahl und Reihenfolge NICHT ändern):
{json.dumps(view, ensure_ascii=False)}
Redigiere jede Szene. Antworte als JSON:
{{"vorher": 1-10 (ganze Zahl), "nachher": 1-10 (ganze Zahl, streng: 9 nur bei wirklich redaktionsreifem Text), "scenes": [{{"i": 0, "text": "...", "keyword": "...", "items": [], "steps": [],
"columns": [], "list_title": "", "lines": []}}], "changes": ["max. 5 wichtigste Änderungen, je max. 12 Wörter"],
"title": "optional besserer Titel (max. 60 Zeichen) oder leer"}}
Gib nur Felder zurück, die die Szene vorher hatte; {f"Wortzahl gesamt {target_words[0]}–{target_words[1]} (ohne Aufruf-Szene; GEMESSENE MÄNGEL haben Vorrang)" if target_words else "Wortzahl gesamt ±10 % zum Original"}."""
    try:
        d, _ = llm.generate_json(prompt)
        out = d.get("scenes") or []
        if len(out) != len(scenes):
            log("Text-Redakteur: Szenenzahl geändert – Fassung verworfen")
            return script
        before = sum(len(s.get("text", "").split()) for s in scenes)
        after = sum(len(str(o.get("text", "")).split()) for o in out)
        if target_words:
            lo_w, hi_w = target_words
            ok_len = before and (lo_w * 0.92 <= after <= hi_w * 1.05 or abs(after - before) / before <= 0.18)
        else:
            ok_len = before and abs(after - before) / before <= 0.18
        if not ok_len:
            log(f"Text-Redakteur: Länge {before}→{after} Wörter zu stark verändert – Fassung verworfen")
            return script
        new = json.loads(json.dumps(script))
        for s, o in zip(new["scenes"], sorted(out, key=lambda x: int(x.get("i", 0)))):
            if str(o.get("text", "")).strip():
                s["text"] = str(o["text"]).strip()
            for k in keep[1:]:
                v = o.get(k)
                if k in s and v and type(v) is type(s[k]) and (not isinstance(v, list) or len(v) == len(s[k])):
                    s[k] = v
        if str(d.get("title", "")).strip() and len(d["title"]) <= 60:
            suffix = " | Bitey erklärt" if explain else " | Bitey"
            new["title"] = d["title"].split(" | ")[0].strip() + suffix
        new["editor"] = {"vorher": _score(d.get("vorher")), "nachher": _score(d.get("nachher")),
                         "changes": d.get("changes", [])[:5]}
        log(f"Text-Redakteur: {_score(d.get('vorher'))}/10 → {_score(d.get('nachher'))}/10 · " + " · ".join(d.get("changes", [])[:3]))
        return new
    except Exception as e:  # noqa: BLE001
        log(f"Text-Redakteur übersprungen: {llm.redact(str(e))[:120]}")
        return script
