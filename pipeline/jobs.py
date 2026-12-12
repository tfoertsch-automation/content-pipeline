"""Was ist heute noch zu tun? (ohne schwere Abhängigkeiten, für den Antwort-Check)"""
from __future__ import annotations

import json
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"


def pending_job(day: str) -> dict | None:
    d = STATE / day
    choice_f, prod_f, fb_f = d / "choice.json", d / "production.json", d / "feedback_pending.json"
    if not (d / "topics.json").exists() or not choice_f.exists():
        return None
    choice = json.loads(choice_f.read_text())
    if choice.get("skip"):
        return None
    fail_f = d / "produce_failed.json"
    if fail_f.exists() and json.loads(fail_f.read_text()).get("count", 0) >= 2:
        return None  # nach 2 Fehlversuchen nicht endlos wiederholen
    prod = json.loads(prod_f.read_text()) if prod_f.exists() else {"versions": []}
    if fb_f.exists():
        fb = json.loads(fb_f.read_text())
        return {"choice": choice, "prod": prod, "feedback": fb.get("text", ""),
                "reuse_script": bool(fb.get("reuse_script"))}
    if not prod["versions"]:
        return {"choice": choice, "prod": prod, "feedback": ""}
    return None
