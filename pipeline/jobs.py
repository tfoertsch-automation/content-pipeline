"""Was ist heute noch zu tun? (ohne schwere Abhängigkeiten, auch für den Antwort-Check)

Zwei Videoarten pro Tag:
- "threat":  Bug des Tages (morgens)        -> production.json, feedback_pending.json, script_vN.json
- "explain": KEV erklärt (nachmittags)       -> production_explain.json, feedback_pending_explain.json, explain_script_vN.json
"""
from __future__ import annotations

import json
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
KINDS = ("threat", "explain")


def suffix(kind: str) -> str:
    return "" if kind == "threat" else "_explain"


def files(d: Path, kind: str) -> dict:
    sx = suffix(kind)
    return {"prod": d / f"production{sx}.json", "fb": d / f"feedback_pending{sx}.json",
            "fail": d / f"produce_failed{sx}.json",
            "script": (lambda v: d / (f"script_v{v}.json" if kind == "threat" else f"explain_script_v{v}.json"))}


def token(kind: str, day: str) -> str:
    p = "BITEY"
    return f"[{p}-VIDEO-{day}]" if kind == "threat" else f"[{p}-ERKL-{day}]"


def llm_cooldown() -> bool:
    """Nach erschöpftem Gemini-Kontingent eine Stunde Pause – verhindert teure Fehlversuche im Minutentakt."""
    f = STATE / "llm_cooldown.json"
    if not f.exists():
        return False
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat() < json.loads(f.read_text()).get("until", "")


def backfill_days() -> list[str]:
    """Ältere Tage, deren Videos nachträglich (neu) produziert werden – state/backfill.json."""
    f = STATE / "backfill.json"
    return json.loads(f.read_text()) if f.exists() else []


def pending_jobs(day: str) -> list[dict]:
    d = STATE / day
    choice_f = d / "choice.json"
    if not (d / "topics.json").exists() or not choice_f.exists():
        return []
    choice = json.loads(choice_f.read_text())
    jobs = []
    for kind in KINDS:
        if kind == "threat" and choice.get("skip"):
            continue
        if kind == "explain" and not choice.get("explainer"):
            continue
        f = files(d, kind)
        if f["fail"].exists() and json.loads(f["fail"].read_text()).get("count", 0) >= 2:
            continue  # nach 2 Fehlversuchen nicht endlos wiederholen
        prod = json.loads(f["prod"].read_text()) if f["prod"].exists() else {"versions": []}
        if prod.get("status") in ("approved", "duplicate"):
            # Freigegeben (oder als Duplikat gestoppt): nie wieder produzieren – liegengebliebenes Feedback verwerfen
            if f["fb"].exists():
                f["fb"].unlink()
            continue
        if f["fb"].exists():
            fb = json.loads(f["fb"].read_text())
            jobs.append({"kind": kind, "choice": choice, "prod": prod, "feedback": fb.get("text", ""),
                         "reuse_script": bool(fb.get("reuse_script")), "from_storyboard": bool(fb.get("from_storyboard")),
                         "auto_approve": bool(fb.get("auto_approve")),
                         "redaktion_note": str(fb.get("redaktion_note") or "")})
        elif not prod["versions"]:
            jobs.append({"kind": kind, "choice": choice, "prod": prod, "feedback": "", "reuse_script": False})
    return jobs


def pending_job(day: str) -> dict | None:
    """Kompatibilität: irgendein offener Job?"""
    jobs = pending_jobs(day)
    return jobs[0] if jobs else None
