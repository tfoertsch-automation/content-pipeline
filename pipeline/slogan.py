"""Einmalige Slogan-Bewertung durch den Viralitäts-Experten (Ergebnis: state/slogan.json)."""
import json
from pathlib import Path

from . import llm
from .virality import PLAYBOOK

CANDIDATES = [
    "Patch it. – KEV", "Stay patched. – KEV", "Bug found. Bug fixed. – KEV", "Squash the bug. – KEV",
    "Patch fast. Sleep well. – KEV", "Don't feed the bugs. – KEV", "Patch before they hack. – KEV",
    "Update. Then relax. – KEV", "Bugs bite. Patches don't. – KEV", "Close the door. – KEV",
    "Kein Patch, kein Feierabend. – KEV", "Bug erkannt, Bug gebannt. – KEV", "Erst patchen, dann Kaffee. – KEV",
]

PROMPT = """Du bist der Viralitäts-Experte des YouTube-Shorts-Kanals "KEV": ein Roboter-Käfer (Bug) erklärt jeden Morgen
den wichtigsten Security-Bug des Tages (Zielgruppe Admins/IT, Kanäle DE und EN) und nachmittags in "KEV erklärt" ein
Security-Thema für Laien. Jedes Video endet mit einem festen Slogan als Wiedererkennungsmerkmal (Signature-Line,
wie ein Catchphrase), aktuell "Patch it. – KEV" (Bug des Tages) und "Wieder was gelernt. – KEV" (Erklärvideo).
{playbook}

Der Kanalbetreiber wünscht einen anderen, stärkeren Slogan für den Bug des Tages. Bewerte diese Kandidaten und schlage
selbst 6 weitere vor. Kriterien je 0–10: merkfähig (Ohrwurm, Rhythmus, kurz), Marken-Bezug (Käfer/Bug/KEV/Patch),
Handlungsaufforderung (bringt Admins zum Patchen), Kommentar-/Meme-Potenzial (würden Zuschauer ihn in Kommentaren
zitieren?), funktioniert gesprochen von einer ruhigen tiefen Stimme in 1–2 s, zweisprachig nutzbar (ein Slogan für DE
und EN oder je ein natürliches Paar), Eigenständigkeit (nicht generisch, kein bekannter fremder Claim).
Prüfe auch, ob ein Slogan zu Clickbait, Angstmache oder Verwechslung mit anderen Marken führen könnte.
KANDIDATEN: {cands}
Antworte als JSON:
{{"ranking": [{{"slogan_de": "...", "slogan_en": "...", "scores": {{"merkfaehig": 0, "marke": 0, "aufforderung": 0,
"meme": 0, "gesprochen": 0, "zweisprachig": 0, "eigenstaendig": 0}}, "total": 0, "warum": "1 Satz", "risiko": "..."}}],
"empfehlung": {{"slogan_de": "...", "slogan_en": "...", "begruendung": "2–3 Sätze"}},
"erklaervideo": {{"behalten": true, "alternative_de": "...", "alternative_en": "...", "begruendung": "1–2 Sätze"}}}}
Sortiere ranking absteigend nach total (Summe), maximal 10 Einträge."""


def main():
    data, model = llm.generate_json(PROMPT.format(playbook=PLAYBOOK, cands=json.dumps(CANDIDATES, ensure_ascii=False)))
    data["model"] = model
    out = Path(__file__).resolve().parent.parent / "state" / "slogan.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(json.dumps(data, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
