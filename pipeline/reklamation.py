"""Reklamations-Gedächtnis: jedes Feedback des Nutzers wird eingeordnet (Ton / Bild-Layout / Text) und dauerhaft
gemerkt. Endprüfung und Text-Redakteur prüfen danach gezielt auf genau diese Fehler – damit derselbe Mangel nicht
zweimal beim Nutzer landet. Ton-/Layout-Reklamationen werden ohne KI-Neuschreiben nur neu gerendert."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "state" / "reklamationen.json"

AUDIO = re.compile(r"rausch|knack|knister|zisch|kleckert|klick|knall|geräusch|noise|hiss|nachhall|stimme|sprecher|"
                   r"aussprache|robot|(wort|ende|schluss)\w*.{0,25}(abgeschnitten|leise|fehlt)|"
                   r"(abgeschnitten|leise).{0,25}(wort|ende|schluss)", re.I)
LAYOUT = re.compile(r"überlag|überdeck|verdeck|überschneid|verrutsch|überlapp|schild|position|zu klein|zu groß|"
                    r"unlesbar|nicht lesbar|schlecht lesbar|abgeschnitten.{0,20}(bild|rand|text oben)|"
                    r"maskottchen|bitey steht|einblendung|logo|anzeige|bei sekunde|sekunde \d", re.I)
TEXT = re.compile(r"hook|satz|sätze|formulier|text|wort(?!.{0,25}(abgeschnitten|leise))|titel|fakt|falsch|quelle|"
                  r"thema|inhalt|erklär|verständlich|langweilig|beispiel|szene \d|kürzer|länger|frage", re.I)


def classify(text: str) -> set[str]:
    cats = set()
    if AUDIO.search(text):
        cats.add("ton")
    if LAYOUT.search(text):
        cats.add("layout")
    # „Am Ende ist Updates abgeschnitten“ ist ein Ton-, kein Textproblem
    rest = AUDIO.sub(" ", LAYOUT.sub(" ", text))
    if TEXT.search(rest) or not cats:
        cats.add("text")
    return cats


def remember(text: str, kind: str, day: str) -> set[str]:
    cats = classify(text)
    try:
        d = json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        d = {"items": []}
    d["items"].append({"text": text[:400], "cats": sorted(cats), "kind": kind, "day": day,
                       "time": datetime.now(timezone.utc).isoformat()})
    d["items"] = d["items"][-60:]
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return cats


def checklist(cat: str | None = None, n: int = 15) -> list[str]:
    """Die letzten Reklamationen als Prüfliste (neueste zuerst)."""
    try:
        items = json.loads(FILE.read_text())["items"]
    except Exception:  # noqa: BLE001
        return []
    out = [i["text"] for i in reversed(items) if cat is None or cat in i.get("cats", [])]
    return list(dict.fromkeys(out))[:n]
