"""Einmalige Slogan-Bewertung durch den Viralitäts-Experten (Ergebnis: state/slogan.json)."""
import json
from pathlib import Path

from . import llm
from .virality import PLAYBOOK

CANDIDATES = [
    "Lücke zu. Ruhe rein.", "Heute gepatcht ist morgen nicht gehackt.", "Patchen ist Pflicht.", "Bleib gepatcht.",
    "Der Bug ist raus.", "Zu, bevor sie reinkommen.", "Update läuft. Angreifer nicht.", "Einmal patchen, bitte.",
    "Nicht morgen. Jetzt.", "Patch first.", "Fix it before they find it.", "Patched is the new safe.",
    "Close it. Before they open it.", "Update today, sleep tonight.",
]
REJECTED = ["Patch it.", "Stay patched.", "Bug found. Bug fixed.", "Squash the bug.", "Patch fast. Sleep well.",
            "Don't feed the bugs.", "Patch before they hack.", "Bug off. Patch on.", "Patch now. Sleep later.",
            "Bug erkannt, Bug gebannt.", "One bug down.", "Scan. Patch. Repeat.", "Erst patchen, dann Kaffee."]

PROMPT = """Du bist der Viralitäts-Experte des YouTube-Shorts-Kanals "KEV": ein Roboter-Käfer (Bug) erklärt jeden Morgen
den wichtigsten Security-Bug des Tages (Zielgruppe Admins/IT, Kanäle DE und EN) und nachmittags in "KEV erklärt" ein
Security-Thema für Laien. Jedes Video endet mit einem festen Slogan als Wiedererkennungsmerkmal (Signature-Line,
wie ein Catchphrase). Das Erklärvideo endet mit "Wieder was gelernt." (bleibt). WICHTIG: Der Betreiber will den Namen
"KEV" NICHT im Slogan und kein angehängtes "– KEV". Diese Slogans hat er bereits ABGELEHNT, schlage nichts Ähnliches vor:
{rejected}
{playbook}

Der Kanalbetreiber wünscht einen anderen, stärkeren Slogan für den Bug des Tages. Bewerte diese Kandidaten und schlage
selbst 10 weitere, möglichst verschiedene vor (trocken, augenzwinkernd, Reim, Befehl, Admin-Insider). Kriterien je 0–10: merkfähig (Ohrwurm, Rhythmus, kurz), Marken-Bezug (Käfer/Bug/Patch/Lücke, Stil des ruhigen Roboter-Käfers),
Handlungsaufforderung (bringt Admins zum Patchen), Kommentar-/Meme-Potenzial (würden Zuschauer ihn in Kommentaren
zitieren?), funktioniert gesprochen von einer ruhigen tiefen Stimme in 1–2 s, zweisprachig nutzbar (ein Slogan für DE
und EN oder je ein natürliches Paar), Eigenständigkeit (nicht generisch, kein bekannter fremder Claim).
Prüfe auch, ob ein Slogan zu Clickbait, Angstmache oder Verwechslung mit anderen Marken führen könnte.
KANDIDATEN: {cands}
Antworte als JSON:
{{"ranking": [{{"slogan_de": "...", "slogan_en": "...", "scores": {{"merkfaehig": 0, "marke": 0, "aufforderung": 0,
"meme": 0, "gesprochen": 0, "zweisprachig": 0, "eigenstaendig": 0}}, "total": 0, "warum": "1 Satz", "risiko": "..."}}],
"empfehlung": {{"slogan_de": "...", "slogan_en": "...", "begruendung": "2–3 Sätze"}},
"erklaervideo_en": "beste englische Entsprechung zu 'Wieder was gelernt.'"}}
Sortiere ranking absteigend nach total (Summe), maximal 12 Einträge."""


def main():
    data, model = llm.generate_json(PROMPT.format(playbook=PLAYBOOK, cands=json.dumps(CANDIDATES, ensure_ascii=False),
                                             rejected=json.dumps(REJECTED, ensure_ascii=False))))
    data["model"] = model
    out = Path(__file__).resolve().parent.parent / "state" / "slogan.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(json.dumps(data, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
