"""Bewertungsübersicht ("Zeugnis") für Storyboard und Video: wo ist das Video stark, wo muss nachgebessert werden.

Werte aus dem Review (Laien-Prüferin, Redakteur, Viralitäts-Experte) plus gemessene Werte aus dem Skript und dem
fertigen Video (Länge, Sprechtempo, Satzlänge, Ton, Bildprüfung)."""
from __future__ import annotations

import html
import re

LABELS = [("hook", "Hook (stoppt das Wischen)"), ("verstaendlich", "Verständlichkeit für Laien"),
          ("spannung", "Spannungsbogen"), ("emotion", "Neugier / Betroffenheit"), ("nutzen", "Nutzen / Tipp"),
          ("bildsprache", "Bildsprache"), ("ende", "Schluss")]
WPS = 2.45  # Sprechtempo der Stimme (Wörter/s). Neu gemessen 25.12. an allen Videos seit 21.12. (Median DE 2,45;
# vorher 2,05 aus dem 13./19.12. – seit dem Pausen-Kürzen spricht die Stimme schneller, Storyboards schätzten
# die Länge ~20 % zu hoch, und fertige Erklärvideos kamen mit 35 s statt 40–50 s heraus)


def spoken_words(text: str) -> int:
    """Wörter, wie die Stimme sie spricht: Zahlen zählen mehrfach („9.3.2“ = neun Punkt drei Punkt zwei = 5,
    „2026“ = 2). 25.12.: drei Versionsnummern machten aus 14 Wörtern 10 s Sprechzeit, das Video wurde 53 statt 45 s."""
    n = 0
    for tok in text.split():
        if not re.search(r"[A-Za-zÄÖÜäöüß0-9]", tok):
            continue
        runs = re.findall(r"\d+", tok)
        if not runs:
            n += 1
            continue
        n += sum(2 if len(r) >= 3 else 1 for r in runs) + len(runs) - 1 + len(re.findall(r"[A-Za-zÄÖÜäöüß]{2,}", tok))
    return n


YEAR_WORDS = re.compile(r"\b(neunzehnhundert|zweitausend)\w*|\b(nineteen|twenty)[- ]\w+\b", re.I)


def chained_scenes(script: dict) -> list[int]:
    """Szenen (1-basiert), die mitten im Satz enden (Komma, „und“, „weshalb“ …). Erlaubt ist das nur in der letzten
    Szene (Schleifen-Brücke mit Doppelpunkt) und direkt vor der eingeschobenen CTA-Szene nie."""
    scenes = script.get("scenes") or []
    last = max((i for i, sc in enumerate(scenes) if sc.get("visual") != "cta"), default=-1)
    out = []
    for i, sc in enumerate(scenes):
        if i == last or sc.get("visual") == "cta":
            continue
        t = (sc.get("text") or "").strip()
        if t and not re.search(r"[.!?…\"“”»«)]$", t):
            out.append(i + 1)
    return out


def has_year(text: str) -> bool:
    """Jahreszahl als Ziffern – oder ausgeschrieben („zweitausendvierundzwanzig“, 27.12.)."""
    return bool(re.search(r"\b(19|20)\d\d\b", text) or YEAR_WORDS.search(text))


def concrete_mitigations(items: list) -> list:
    """„Kein Nutzer-Update nötig“ o. ä. ist keine Maßnahme (27.12., Coinbase-Vorfall ohne Patch)."""
    return [m for m in items or [] if not re.search(r"(?i)\b(kein|keine|nicht|no|not)\b.*\b(nötig|erforderlich|needed|required)\b", str(m))]


HOOK_WEAK_START = re.compile(r"(?i)^\s*(was wäre,? wenn|die (fach|news)seite|laut\b|berichten zufolge|heute\b|bei einem\b|"
                             r"in diesem video|es gibt\b|wusstest du|what if\b|according to\b|today\b)")
HOOK_YOU = re.compile(r"(?i)\b(du|dich|dir|dein\w*|wer|you|your|anyone who)\b")
HOOK_NUMBER = re.compile(r"(?i)\d|\b(zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|zwölf|hundert\w*|tausend\w*|"
                         r"million\w*|milliard\w*|two|three|four|five|ten|hundred|thousand|billion)\b")


def hook_problems(text: str) -> list[str]:
    """Regelbasierte Hook-Prüfung (Lernsession 01.01.2027). Eigene Analytics 21.–31.12.: Hooks ohne Zuschauer-Bezug
    und ohne Zahl („Geheime Passwörter im Quellcode gefährden Server.“, „Coinbase an Weihnachten: …“) hatten im
    Median 79 Aufrufe (DE), Hooks mit du/wer/Zahl („Wer ein iPhone/eine PS5 nutzt …“) 204. Tobias 31.12.:
    „Hook spannungslos“ beim „Was wäre, wenn …“-Hook. Creator-Analysen: die ganze Geschichte in einem Satz mit
    Wendung, konkret (Ort/Zahl/du) in den ersten Sekunden."""
    first = re.split(r"(?<=[.!?])\s+", (text or "").strip())[0]
    out = []
    if HOOK_WEAK_START.search(first):
        out.append("beginnt mit Floskel/Quelle/Gedankenexperiment statt mit der Folge")
    if not (HOOK_YOU.search(first) or HOOK_NUMBER.search(first)):
        out.append("kein Zuschauer-Bezug (du/dein/wer) und keine konkrete Zahl")
    if len(first.split()) > 14:
        out.append(f"{len(first.split())} Wörter · max. 14")
    return out


def _icon(v: float, top: float = 10) -> str:
    r = v / top
    return "🟢" if r >= 0.85 else ("🟡" if r >= 0.7 else "🔴")


def metrics(script: dict, explain: bool, qa: dict | None = None) -> list[tuple[str, str, bool]]:
    """Gemessene Werte: (Name, Wert, im Zielbereich?)."""
    texts = [s.get("text", "") for s in script.get("scenes", []) if s.get("visual") != "cta"]  # ohne festen Abschluss
    words = sum(spoken_words(t) for t in texts)
    from .brand import LENGTH
    lo, hi = LENGTH["explain" if explain else "threat"]
    dur = None
    a = ((qa or {}).get("de") or {}).get("audio") or {}
    if a.get("duration"):
        cta_words = sum(spoken_words(s.get("text", "")) for s in script.get("scenes", []) if s.get("visual") == "cta")
        dur = float(a["duration"]) - cta_words / WPS
    est = dur or words / WPS
    # Sätze über Szenengrenzen hinweg messen (27.12.: jede Szene endete auf „und“/„weshalb“ – das ganze Erklärvideo
    # war EIN Satz, gemessen wurden aber nur die Szenen-Bruchstücke); die Schleifen-Brücke am Ende zählt nicht mit
    sents = [x for x in re.split(r"(?<=[.!?])\s+", " ".join(texts)) if x.strip()]
    longest = max((len(x.split()) for x in sents), default=0)
    out = [("Länge", f"{est:.0f} s{' (geschätzt)' if not dur else ''} · Ziel {lo}–{hi} s", lo - 3 <= est <= hi + 3),
           ("Längster Satz", f"{longest} Wörter · Ziel ≤ 16", longest <= 16),
           ("Szenen", f"{len(texts)} · je ~{est / max(len(texts), 1):.0f} s", 3 <= est / max(len(texts), 1) <= 9)]
    chain = chained_scenes(script)
    out.append(("Ganze Sätze", "jede Szene endet mit Punkt/Fragezeichen" if not chain else
                f"Szene {', '.join(map(str, chain[:4]))} endet mitten im Satz – nur die letzte Szene darf offen enden",
                not chain))
    out.extend(_abnahme(script, explain))
    from . import bildtext
    bt = bildtext.check(script)
    out.append(("Bild = Text", "alles Eingeblendete wird gesprochen" if not bt else "; ".join(bt[:4]), not bt))
    if "quellen_gelesen" in script:  # 01.01.: Recherche 429 -> 0 Quellen, Skript erfunden, Tor meldete nur die Satzlänge
        nq = int(script.get("quellen_gelesen") or 0)
        out.append(("Quellen", f"{nq} im Volltext gelesen" if nq else "keine lesbare Quelle – Inhalt unbelegt", nq >= 1))
    if a:
        if a.get("lufs") is not None:
            out.append(("Lautheit", f"{a['lufs']} LUFS · Ziel −14", -15.2 <= float(a["lufs"]) <= -12.5))
        if a.get("end_clean") is not None:
            out.append(("Ende ohne Rauschen", "geprüft und sauber" if a["end_clean"] else "Rauschen nach dem letzten Wort",
                        bool(a["end_clean"])))
        if a.get("end_isolated"):
            out.append(("Schleifen-Übergang", "letztes Wort steht abgesetzt nach einer Pause", False))
        if a.get("sync_max_s") is not None:
            out.append(("Untertitel-Sync", f"max. {a['sync_max_s']} s Versatz", float(a["sync_max_s"]) <= 0.4))
    v = ((qa or {}).get("de") or {}).get("vision") or {}
    if v.get("ok") is not None:  # nur echte Bildfehler zählen, Kleinigkeiten ("minor") sind kein Nachbesserungspunkt
        major = [i for i in (v.get("issues") or []) if (i.get("severity") or "").lower() != "minor"]
        minor = len(v.get("issues") or []) - len(major)
        try:
            from . import llm
            weak = llm.weak_models_used()
            if weak:
                out.append(("KI-Modell", "Tageskontingent knapp – schwächeres Modell (" + ", ".join(weak[:2]) + ")", False))
        except Exception:  # noqa: BLE001
            pass
        ed = script.get("editor") or {}
        if ed.get("nachher"):
            out.append(("Text-Redakteur", f"{ed.get('vorher')}/10 → {ed.get('nachher')}/10", int(ed.get("nachher") or 0) >= 8))
        rep = script.get("clip_report") or []
        if rep:
            ok = [r for r in rep if r.get("ok")]
            out.append(("Clips", (f"{len(ok)} von {len(rep)} geprüft und übernommen"
                                  + (f" · Passung {min(r['fit'] for r in ok)}/10 · lesbar {min(r['readable'] for r in ok)}/10" if ok else "")
                                  if ok else f"{len(rep)} geprüft, keiner passend → animiert"), True))
        out.append(("Bildprüfung", ("ohne Befund" if not major else f"{len(major)} Fehler: " + "; ".join(
            str(i.get("issue", ""))[:60] for i in major[:2])) + (f" ({minor} Kleinigkeit(en))" if minor else ""), not major))
    return out


def _review(res: dict) -> dict:
    rv = res.get("reviews") or []
    return next((r for r in reversed(rv) if r.get("chosen")), rv[-1] if rv else {})


def telegram_text(res: dict, explain: bool, qa: dict | None = None) -> str:
    rev = _review(res)
    sc = rev.get("scorecard") or {}
    vir = ((res.get("viral") or [{}])[-1]).get("viral_score")
    lines = ["📊 <b>Bewertung</b>"]
    if vir is not None:
        lines.append(f"{_icon(vir, 100)} Viralität gesamt: <b>{vir}</b>/100")
    if rev.get("laien_score") is not None:
        lines.append(f"{_icon(rev['laien_score'])} Verständlichkeit gesamt: <b>{rev['laien_score']}</b>/10")
    for k, lab in LABELS:
        v = sc.get(k)
        if isinstance(v, (int, float)):
            lines.append(f"{_icon(v)} {lab}: {v:g}/10")
    lines.append("\n📏 <b>Gemessen</b>")
    for name, val, ok in metrics(res.get("de") or {}, explain, qa):
        lines.append(f"{'✅' if ok else '⚠️'} {name}: {html.escape(val, quote=False)}")
    fc = res.get("factcheck") or {}
    lines.append(f"{'✅' if fc.get('all_ok') else '⚠️'} Fakten: {'alles belegt' if fc.get('all_ok') else 'Hinweise im Bericht'}")
    if rev.get("strengths"):
        lines.append("\n💪 <b>Stark</b>\n" + "\n".join(f"• {html.escape(x, quote=False)}" for x in rev["strengths"][:3]))
    # „Nachbessern“ wird nicht mehr angezeigt (Wunsch 26.12.): die Agenten erledigen das vor dem Senden selbst
    return "\n".join(lines)


def html_block(res: dict, explain: bool, qa: dict | None = None) -> str:
    """Für den ausführlichen Bericht (HTML)."""
    t = telegram_text(res, explain, qa)
    return ('<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;background:#f6f8fa;'
            'border-radius:8px;padding:10px 12px;margin:10px 0">' + t.replace("\n", "<br>") + "</div>")


def _norm(t: str) -> str:
    return re.sub(r"[^a-zäöüß0-9 ]", "", t.lower()).strip()


def _abnahme(script: dict, explain: bool) -> list[tuple[str, str, bool]]:
    """Feste Abnahme-Punkte aus allen bisherigen Reklamationen (Review 23.12.) – gehen als offene Punkte
    in die Überarbeitungsrunden, damit sie VOR dem Storyboard behoben sind statt erst nach deinem Feedback."""
    from difflib import SequenceMatcher
    from . import lesezeit
    scenes = script.get("scenes") or []
    out = []
    # 1) Wiederholungen (z. B. doppelte Frage am Ende, 21.12.)
    sents = [(_norm(x), i) for i, sc in enumerate(scenes) if sc.get("visual") != "cta" for x in re.split(r"(?<=[.!?:])\s+", sc.get("text", "")) if len(x.split()) >= 4]
    q = _norm(script.get("cta_question") or "")
    if q:
        sents.append((q, -1))
    dup = []
    for a in range(len(sents)):
        for b in range(a + 1, len(sents)):
            if sents[a][1] != sents[b][1] and SequenceMatcher(None, sents[a][0], sents[b][0]).ratio() > 0.8:
                dup.append(sents[b][0][:40])
    out.append(("Keine Wiederholung", "ok" if not dup else "doppelt: „" + dup[0] + "…“", not dup))
    # 2) Lesezeit: Grafik braucht nicht mehr Zeit, als Sprechen + Pause hergeben (23.12.)
    slow = []
    for i, sc in enumerate(scenes, 1):
        if sc.get("visual") in lesezeit.PANELS:
            need = lesezeit.needed({**sc, "items": lesezeit.version_items(script)} if sc.get("visual") == "versions" else sc)
            spoken = spoken_words(sc.get("text", "")) / WPS
            if need > spoken + lesezeit.MAX_PAD:
                slow.append(f"Szene {i} braucht {need:.0f} s Lesezeit, gesprochen nur {spoken:.0f} s")
    out.append(("Grafik lesbar", "ok" if not slow else slow[0] + " – Text in der Grafik kürzen oder ausführlicher sprechen", not slow))
    # 3) Hook (erster Satz): Folge für dich oder konkrete Zahl, keine Floskel (Lernsession 01.01.2027)
    if scenes:
        hp = hook_problems(scenes[0].get("text", ""))
        out.append(("Hook", "Folge für dich / konkrete Zahl im ersten Satz" if not hp else "; ".join(hp) +
                    " – die ganze Geschichte in einem Satz mit Wendung, z. B. „Wer ein iPhone nutzt, verliert gerade "
                    "die Kontrolle über AirDrop.“", not hp))
    # 4) Pflichtinhalte
    txt = " ".join(sc.get("text", "") for sc in scenes)
    if explain:
        ok = has_year(txt)
        out.append(("Echtes Beispiel", "realer Fall mit Jahr genannt" if ok else
                    "kein realer Vorfall mit Jahr (z. B. „2024 bei Booking.com …“)", ok))
    else:
        mit = concrete_mitigations(script.get("mitigations"))
        ok = any(sc.get("visual") in ("mitigations", "list") for sc in scenes) and len(mit) >= 2
        patch = bool([f for f in script.get("fixed") or [] if re.search(r"\d", str(f))])
        out.append(("Schutzmaßnahmen", f"{len(mit)} konkrete Maßnahmen" if ok else
                    f"nur {len(mit)} Maßnahme(n) – mind. 2 konkrete Schritte " + (
                        "(Update + Sofortmaßnahme)" if patch else
                        "(kein Patch für Nutzer: 2–3 Schritte, die Zuschauer jetzt selbst tun können, z. B. Phishing "
                        "im Namen des Dienstes erkennen, 2FA per App/Passkey; „kein Update nötig“ zählt nicht)"), ok))
    clips = [sc["broll_pick"]["url"] for sc in scenes if isinstance(sc.get("broll_pick"), dict)]
    if len(clips) != len(set(clips)):
        out.append(("Clips verschieden", "derselbe Clip kommt mehrfach vor", False))
    return out
