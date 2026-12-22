"""Viralitäts-Experte: bewertet Skripte nach Short-Form-Kriterien und verhandelt mit dem Skript-Agenten.

Wie im Lebersorger-Setup: Skript-Agent schreibt -> Viralitäts-Experte vergibt einen Score (0–100) und konkrete
Änderungen -> Skript-Agent setzt um -> bis der Score die Schwelle erreicht (max. 2 Runden).
Fakten bleiben unangetastet (danach läuft ohnehin der Faktenprüfer). Sobald es echte Zuschauerzahlen gibt
(state/analytics/learnings.json, kommt mit Etappe 4), fließen die eigenen Erkenntnisse in die Bewertung ein."""
from __future__ import annotations

import json
from pathlib import Path

from . import llm

STATE = Path(__file__).resolve().parent.parent / "state"
THRESHOLD = 85   # Mindest-Viralität (Vorgabe Nutzer 18.12.)
LAIEN_MIN = 9    # Mindest-Verständlichkeit für Laien

PLAYBOOK = """SHORT-FORM-PLAYBOOK (YouTube Shorts / Reels, Tech-Nische):
1. Hook (erste 1,5 s, max. 10 Wörter): konkret, Spannung oder Überraschung, kein Begrüßen, kein "Heute geht es um".
   Starke Muster: konkrete Folge ("Angreifer übernehmen X ohne Passwort"), Gegen-Intuition, direkte Betroffenheit
   ("Nutzt ihr X? Dann ..."), offene Frage mit Spannung.
2. Ein Gedanke pro Video, roter Faden, jede Szene beantwortet eine Frage, die die vorige aufwirft (Open Loops).
3. Kein Wort verschenkt: keine Füllwörter, keine Wiederholung, kurze Sätze, aktive Verben.
4. Muster-Unterbrechung alle 3–6 s (neue Grafik, Wechsel Maskottchen/Panel) – visuelle Abwechslung.
5. Konkrete Zahlen und Namen statt Allgemeinplätze.
6. Payoff vor dem Ende: der Zuschauer bekommt, was der Hook versprochen hat.
7. Ende kurz, ohne Abschiedsfloskel; fester Abschluss als Wiedererkennung.
8. Titel: Neugier + Keyword, max. 60 Zeichen, kein Clickbait, das nicht eingelöst wird."""


def _learnings() -> str:
    f = STATE / "analytics" / "learnings.json"
    if not f.exists():
        return ""
    try:
        return "EIGENE ERKENNTNISSE AUS DEN ZUSCHAUERZAHLEN DIESES KANALS (höher gewichten als das Playbook):\n" + \
            "\n".join("- " + x for x in json.loads(f.read_text()).get("learnings", [])[:12])
    except (OSError, ValueError):
        return ""


def evaluate(script: dict, explain: bool) -> dict:
    fmt = "Erklärvideo 'Bitey erklärt' (40–50 s, für Laien)" if explain else "News-Short 'Bug des Tages' (30–42 s, für Laien ohne IT-Vorwissen)"
    prompt = f"""Du bist der Viralitäts-Experte des Kanals Bitey ({fmt}). Deine einzige Aufgabe: die Chance erhöhen, dass
das Video weitergeschaut und geteilt wird. Fakten, Zahlen, CVE-Nummern und Versionen darfst du NICHT ändern oder
bezweifeln (sie sind geprüft und dein Wissen kann veraltet sein).
{PLAYBOOK}
{_learnings()}
SKRIPT: {json.dumps(script, ensure_ascii=False)}
Bewerte und antworte als JSON:
{{"viral_score": 0-100, "hook_score": 0-10, "retention_risks": ["Szene N: warum Zuschauer hier wegwischen"],
"hook_variants": ["3 alternative Hooks, je max. 10 Wörter, gleiche Fakten"],
"title_variants": ["2 Titel-Alternativen"],
"changes": ["konkrete, umsetzbare Änderungen an Text/Reihenfolge/Grafik"],
"verdict": "approve|revise"}}
"approve" nur ab viral_score {THRESHOLD}."""
    data, _ = llm.generate_json(prompt)
    data["viral_score"] = int(data.get("viral_score") or 0)
    return data


def apply(script: dict, review: dict, explain: bool, style: str, schema: str) -> dict:
    """Skript-Agent setzt die Änderungen des Viralitäts-Experten um (gleiche Fakten)."""
    prompt = f"""{style}
Du bist der Skript-Agent. Der Viralitäts-Experte hat dein Skript mit {review.get('viral_score')}/100 bewertet.
Setze seine Änderungen um. Nutze, falls besser, eine seiner Hook-Varianten. Fakten, Zahlen, CVE-Nummern, Versionen,
Quellen-Nummern (src) und die Länge bleiben im Rahmen; erfinde nichts Neues.
ÄNDERUNGEN: {json.dumps(review.get('changes', []), ensure_ascii=False)}
ABSPRUNG-RISIKEN: {json.dumps(review.get('retention_risks', []), ensure_ascii=False)}
HOOK-VARIANTEN: {json.dumps(review.get('hook_variants', []), ensure_ascii=False)}
SKRIPT: {json.dumps(script, ensure_ascii=False)}
Antworte mit dem vollständigen Skript als JSON nach diesem Schema:
{schema}"""
    data, _ = llm.generate_json(prompt)
    return data


def negotiate(script: dict, explain: bool, style: str, schema: str, clean, log=print, rounds: int = 2) -> tuple[dict, list]:
    """Hin und her zwischen Skript-Agent und Viralitäts-Experte. Gibt (Skript, Verlauf) zurück."""
    history = []
    for r in range(rounds + 1):
        try:
            rev = evaluate(script, explain)
        except Exception as e:  # noqa: BLE001
            log(f"Viralitäts-Experte nicht erreichbar: {llm.redact(str(e))[:120]}")
            break
        history.append({k: rev.get(k) for k in ("viral_score", "hook_score", "retention_risks", "hook_variants",
                                                  "title_variants", "changes", "verdict")})
        log(f"Viralität Runde {r+1}: {rev['viral_score']}/100")
        if rev["viral_score"] >= THRESHOLD or r == rounds:
            break
        try:
            new = clean(apply(script, rev, explain, style, schema))
        except Exception as e:  # noqa: BLE001
            log(f"Überarbeitung fehlgeschlagen: {llm.redact(str(e))[:120]}")
            break
        if new.get("scenes"):
            if explain:
                new["format"] = "explain"
            script = new
    return script, history


def review(script: dict, explain: bool, style: str, rules: str, keep: str = "", fix: list | None = None) -> dict:
    """Redakteur + Viralitäts-Experte in EINEM Aufruf (spart Kontingent): bewertet und liefert bei Bedarf
    direkt die überarbeitete Fassung."""
    fmt = "Erklärvideo 'Bitey erklärt' (40–50 s, für Laien)" if explain else "News-Short 'Bug des Tages' (30–42 s, für Laien ohne IT-Vorwissen)"
    from .cta import loop
    loop_note = ("SCHLEIFEN-MODUS: ende = wie nahtlos der letzte Satz in den ersten (Hook) übergeht – kein Slogan, keine "
                 "Verabschiedung, keine Zuschauerfrage am Ende (die kommt automatisch nach ca. 2/3). Ein fehlender "
                 "Abschluss-Slogan ist hier KEIN Mangel.") if loop() else ""
    prompt = f"""Ihr seid zu dritt: eine LAIEN-PRÜFERIN (keine IT-Kenntnisse, prüft jeden Satz mit dem
13-Jährigen-Test und jeden Vergleich mit dem Fünf-Punkte-Test: wirklich nötig, macht es leichter, kürzer als direkt,
fachlich genau, klingt natürlich – Vergleiche aus Theater/Film/Sport/Krieg o. Ä. fallen immer durch), ein strenger Short-Form-REDAKTEUR (Klarheit, Aufbau, Pflicht-Szenen, Länge: {rules}) und der
VIRALITÄTS-EXPERTE des Kanals Bitey ({fmt}), der die Chance erhöht, dass weitergeschaut und geteilt wird.
Fakten, Zahlen, CVE-Nummern, Versionen und Jahreszahlen sind gegen aktuelle Quellen geprüft – NIE ändern oder bezweifeln
(euer Wissen kann veraltet sein), keine neuen Fakten erfinden.
{PLAYBOOK}
{_learnings()}
{style}
SKRIPT: {json.dumps(script, ensure_ascii=False)}
{("ÄNDERUNGSWÜNSCHE DES NUTZERS (sind umgesetzt und MÜSSEN beim Überarbeiten erhalten bleiben): " + keep) if keep else ""}
{("GEMESSENE MÄNGEL (müssen in der Überarbeitung behoben werden): " + "; ".join(fix)) if fix else ""}
Bewertet ehrlich und streng – die Werte entscheiden, ob das Video in Produktion geht.
"improve" enthält nur ECHTE Mängel der eingereichten Fassung, die Zuschauer merken würden – keine Geschmacksfragen.
Ist nichts mehr nachzubessern, bleibt "improve" leer ([]). Ein Storyboard geht erst raus, wenn "improve" leer ist.
Gibt es GEMESSENE MÄNGEL oder Punkte in "improve", MUSST du rewrite_needed=true setzen und in "improved" die komplett
überarbeitete Fassung liefern, in der alle Punkte behoben sind (z. B. zu kurz -> Szenen inhaltlich ergänzen, nicht
strecken; zu lange Sätze -> teilen). Die Überarbeitung soll alle Punkte auf einmal lösen, nicht nur einen.
SCORECARD (bewertet die EINGEREICHTE Fassung, nicht eure Überarbeitung): hook = stoppt das Wischen in 2 s;
verstaendlich = Laien verstehen alles; spannung = Spannungsbogen, kein Durchhänger bis zum Ende; nutzen = konkreter,
machbarer Tipp für Zuschauer; emotion = Neugier/Betroffenheit ("betrifft mich das?"); bildsprache = Szenen lassen
sich klar bebildern und Bild passt zum Text; ende = starker Schluss, idealerweise Rückbezug auf den Anfang.
{loop_note}
Mehr als EIN Vergleich/Bild im ganzen Skript (z. B. Rezeption + Schaufenster + Tresor) -> laien_score höchstens 6.
Bewertet getrennt und überarbeitet bei Bedarf selbst. rewrite_needed = true, wenn laien_issues oder improve nicht leer sind,
laien_score < {LAIEN_MIN}, hook_score < 8,
viral_score < {THRESHOLD},
eine Pflicht-Szene fehlt oder die Länge nicht passt.
Antworte als JSON: {{"score": 1-10, "hook_score": 1-10, "laien_score": 1-10,
"laien_issues": ["Szene N: '<Zitat>' -> einfacher: '...'"], "issues": ["Redakteur: ..."], "viral_score": 0-100,
"retention_risks": ["Szene N: ..."], "hook_variants": ["3 alternative Hooks, max. 10 Wörter"],
"title_variants": ["2 Titel"], "changes": ["was ihr geändert habt / ändern würdet"],
"scorecard": {{"hook": 1-10, "verstaendlich": 1-10, "spannung": 1-10, "nutzen": 1-10, "emotion": 1-10,
  "bildsprache": 1-10, "ende": 1-10}},
"strengths": ["2 konkrete Stärken, je max. 12 Wörter"],
"improve": ["2–3 konkrete Nachbesserungen der bewerteten Fassung, je 'Szene N: …', max. 15 Wörter"],
"rewrite_needed": true|false,
"improved": <vollständiges Skript im selben Schema, nur wenn rewrite_needed, sonst null>}}"""
    data, _ = llm.generate_json(prompt)
    data["viral_score"] = int(data.get("viral_score") or 0)
    return data
