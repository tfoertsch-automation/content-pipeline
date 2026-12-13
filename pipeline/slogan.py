"""Slogan-Suche: Generator und strenger, unabhängiger Bewerter (Viralitäts-Experte) im Wechsel,
bis genug Slogans mit 85–100 Punkten gefunden sind. Ergebnis: state/slogan.json"""
import json
from pathlib import Path

from . import llm
from .virality import PLAYBOOK

REJECTED = ["Patch it.", "Stay patched.", "Bug found. Bug fixed.", "Squash the bug.", "Patch fast. Sleep well.",
            "Don't feed the bugs.", "Patch before they hack.", "Bug off. Patch on.", "Patch now. Sleep later.",
            "Bug erkannt, Bug gebannt.", "One bug down.", "Scan. Patch. Repeat.", "Erst patchen, dann Kaffee.",
            "Lücke zu. Kaffee auf.", "Lücke zu. Ruhe rein.", "Kein Reboot, kein Mitleid.", "Euer Port, eure Pflicht.",
            "Update läuft. Angreifer nicht.", "Root bleibt sicher.", "Patchen ist Pflicht.", "Der Bug ist raus."] + ["Clean diff, calm pulse.", "Understood. Fixed. Off duty.", "Uptime saved. For now.", "Port closed. World quiet.", "Tomorrow burns elsewhere.", "Bug out. Gears turning.", "Nothing's burning. Not yet.", "Pager silent. Coffee hot.", "Tuesday saved.", "No root for strangers.", "Prod survives today.", "Back to the shell.", "Silence in root.", "Another hacker unemployed.", "Keys rotated. Hatches down.", "Tickets wait. I don't.", "Exit code: zero.", "Prod breathes out.", "Status two hundred. Carry on.", "Kernel relaxed. Admin too.", "Hatch sealed. Breathe easy.", "Bug dies, server survives.", "Terminal closed. World safe.", "Stack intact. Mind clear.", "Zero-day survived.", "Payload starved.", "On-call may sleep.", "Nothing overflows.", "All green. Until tomorrow.", "Perimeter holds. Day saved."]

CONTEXT = """KANAL: YouTube Shorts "KEV" – ein ruhiger Roboter-Käfer (Bug) mit tiefer Stimme stellt jeden Morgen den
wichtigsten Security-Bug des Tages vor (Zielgruppe Admins/IT, deutscher und englischer Kanal). Jedes Video endet mit
einem festen Slogan (Signature-Line, gesprochen in 1–2 s, ohne den Namen "KEV"). NEU: EIN englischer Slogan für
BEIDE Kanäle (auch deutsche Admins verstehen und zitieren ihn, IT-Englisch ist dort Alltag). Das Erklärvideo endet mit
"Wieder was gelernt." – der neue Slogan soll dazu passen (ähnlich kurz, aber eigener Charakter)."""

RUBRIC = """BEWERTUNG 0–100, STRENG wie ein Werbetexter-Juror. Kalibrierung (Referenz, nicht vorschlagen):
"Just do it." = 97, "Red Bull verleiht Flügel." = 95, "Wieder was gelernt." (Sendung mit der Maus) = 90,
"Have a break, have a KitKat." = 92, "Patch it." = 50, "Bleib sicher." = 30.
Kriterien: Ohrwurm/Rhythmus/Kürze (25), eigenständig & unverwechselbar (20), Bezug zu Bug/Lücke/Patch und zum
ruhigen Käfer (15), bringt Admins zum Handeln (15), Zitier-/Meme-Potenzial in Kommentaren (15), funktioniert auf
IT-Leuten in Deutschland und international sofort verständlich, kein Übersetzen nötig (10). Abzug für Floskel, Clickbait, Angstmache, Holprigkeit, Verwechslung mit
bekannten Claims (Plagiat = 0)."""


def generate(seen: list[str], best: list[dict], n: int = 16) -> list[dict]:
    prompt = f"""{CONTEXT}
Du bist ein preisgekrönter Werbetexter. Erfinde {n} NEUE englische Slogans (Feld "de" = gleicher englischer Text), sehr unterschiedliche Ansätze:
Wortspiel mit Bug/Käfer, Mini-Reim, trockener Admin-Humor, Zwei-Wort-Befehl, Paradox, Insider (Patchday, Reboot,
Zero-Day), Gegenstück zu "Wieder was gelernt.". Max. 5 Wörter, natürlich gesprochen.
NICHT verwenden (abgelehnt/schon bewertet): {json.dumps(seen, ensure_ascii=False)}
{"Bisher beste (als Richtung, nicht kopieren): " + json.dumps(best, ensure_ascii=False) if best else ""}
Antworte als JSON: {{"slogans": [{{"de": "...", "en": "..."}}]}}"""
    data, _ = llm.generate_json(prompt)
    return [s for s in data.get("slogans", []) if isinstance(s, dict) and s.get("de")]


def judge(cands: list[dict]) -> list[dict]:
    prompt = f"""{CONTEXT}
Du bist der unabhängige Viralitäts-Experte des Kanals und hast diese Slogans NICHT selbst geschrieben.
{PLAYBOOK}
{RUBRIC}
SLOGANS: {json.dumps(cands, ensure_ascii=False)}
Antworte als JSON: {{"bewertung": [{{"de": "...", "en": "...", "punkte": 0, "teil": {{"ohrwurm": 0, "eigen": 0,
"bezug": 0, "handeln": 0, "meme": 0, "zweisprachig": 0}}, "warum": "1 Satz", "schwaeche": "1 Satz"}}]}}"""
    data, _ = llm.generate_json(prompt)
    items = data if isinstance(data, list) else data.get("bewertung", [])
    return [b for b in items if isinstance(b, dict)]


def main():
    seen, scored = list(REJECTED), []
    for rnd in range(4):
        best = sorted(scored, key=lambda x: -x.get("punkte", 0))[:3]
        cands = generate(seen, [{"de": b["de"], "en": b["en"], "punkte": b["punkte"]} for b in best])
        seen += [c["de"] for c in cands] + [c.get("en", "") for c in cands]
        res = judge(cands)
        for r in res:
            r["runde"] = rnd + 1
        scored += res
        top = [s for s in scored if 85 <= s.get("punkte", 0)]
        print(f"Runde {rnd+1}: {len(res)} bewertet, bisher {len(top)} mit >= 85 Punkten", flush=True)
        Path(__file__).resolve().parent.parent.joinpath("state", "slogan.json").write_text(json.dumps(
            {"finalisten": sorted(scored, key=lambda x: -x.get("punkte", 0))[:8], "anzahl_bewertet": len(scored),
             "alle": sorted(scored, key=lambda x: -x.get("punkte", 0))[:30], "zwischenstand": True},
            ensure_ascii=False, indent=2))
        if any(x.get("punkte", 0) >= 95 for x in scored) and len(top) >= 5:
            break
    # Gegenprobe: die besten noch einmal unabhängig bewerten (gegen Ausreißer nach oben)
    finalists = sorted(scored, key=lambda x: -x.get("punkte", 0))[:8]
    second = {(b.get("de") or "").strip(): b.get("punkte", 0) for b in judge([{"de": f["de"], "en": f["en"]} for f in finalists])}
    for f in finalists:
        f["punkte_2"] = second.get(f["de"].strip())
        f["punkte_schnitt"] = round((f["punkte"] + (f["punkte_2"] or f["punkte"])) / 2)
    finalists.sort(key=lambda x: -x["punkte_schnitt"])
    out = {"finalisten": finalists, "anzahl_bewertet": len(scored),
           "alle": sorted(scored, key=lambda x: -x.get("punkte", 0))[:30]}
    Path(__file__).resolve().parent.parent.joinpath("state", "slogan.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2))
    print(json.dumps(finalists, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
