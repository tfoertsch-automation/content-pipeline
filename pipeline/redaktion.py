"""Claude-Redaktion: Telegram-Feedback wird von derselben Claude-Instanz bearbeitet wie im Chat.

Ablauf: Feedback landet in state/redaktion_queue.json. Ein stündlicher Claude-Lauf (geplante Aufgabe
„Bitey Redaktion") behebt die Ursache im Code/den Regeln, schreibt das neue Skript und stößt die
Produktion an – genau wie bei einer Korrektur im Chat. Holt Claude einen Eintrag nicht binnen
FALLBACK_MIN ab, übernimmt die bisherige automatische Pipeline, damit nichts liegen bleibt.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
QUEUE = STATE / "redaktion_queue.json"
FALLBACK_MIN = 100


def active() -> bool:
    """Erst aktiv, wenn die geplante Claude-Aufgabe eingerichtet ist (state/redaktion.json)."""
    try:
        return bool(json.loads((STATE / "redaktion.json").read_text()).get("aktiv"))
    except Exception:  # noqa: BLE001
        return False


def _load() -> list[dict]:
    try:
        return json.loads(QUEUE.read_text())
    except Exception:  # noqa: BLE001
        return []


def _save(q: list[dict]) -> None:
    QUEUE.write_text(json.dumps(q[-200:], ensure_ascii=False, indent=2))


def enqueue(day: str, kind: str, version: int, text: str, cats: list[str], fb: dict) -> None:
    q = _load()
    q.append({"day": day, "kind": kind, "version": version, "text": text, "cats": list(cats),
              "queued": datetime.now(timezone.utc).isoformat(), "status": "open", "fallback_fb": fb})
    _save(q)


def open_for(day: str, kind: str) -> bool:
    return any(e["day"] == day and e["kind"] == kind and e["status"] in ("open", "in_progress") for e in _load())


def fallback(log=print) -> None:
    """Nicht abgeholte Einträge an die automatische Pipeline übergeben."""
    q, now, changed = _load(), datetime.now(timezone.utc), False
    from .jobs import files
    for e in q:
        if e["status"] != "open":
            continue
        age = (now - datetime.fromisoformat(e["queued"])).total_seconds() / 60
        if age < FALLBACK_MIN:
            continue
        fl = files(STATE / e["day"], e["kind"])
        if not fl["fb"].exists():
            fl["fb"].write_text(json.dumps(e["fallback_fb"], ensure_ascii=False))
        e["status"], changed = "fallback", True
        log(f"Redaktion: {e['day']} {e['kind']} nicht abgeholt → automatische Pipeline")
    if changed:
        _save(q)
