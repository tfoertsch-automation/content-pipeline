"""Claude-Redaktion: Telegram-Feedback wird von derselben Claude-Instanz bearbeitet wie im Chat.

Ablauf: Feedback landet in state/redaktion_queue.json. Ist das Secret CLAUDE_REDAKTION_TOKEN gesetzt, startet
reply.yml die geplante Claude-Aufgabe „Bitey Redaktion" sofort über deren API-Auslöser (nach dem State-Commit,
damit Claude den Eintrag schon sieht). Ohne Token oder wenn der Start scheitert, holt der stündliche Lauf
(7–22 Uhr Berlin) den Eintrag ab. Holt Claude einen Eintrag bis zur Frist nicht ab, übernimmt die bisherige
automatische Pipeline, damit nichts liegen bleibt. Die Frist richtet sich nach dem nächsten möglichen
Claude-Start (früher starr 100 Minuten – Feedback ab ca. 21 Uhr ging dadurch nie an Claude).

Während Claude an einem Eintrag arbeitet (status in_progress), werden weitere Telegram-Antworten zu diesem
Video als Nachtrag an den Eintrag gehängt statt als neues Feedback – Claude liest sie vor jeder Version.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

STATE = Path(__file__).resolve().parent.parent / "state"
QUEUE = STATE / "redaktion_queue.json"
CFG = STATE / "redaktion.json"
BERLIN = ZoneInfo("Europe/Berlin")
GRACE_MIN = 45            # so lange nach dem (erwarteten) Claude-Start darf der Eintrag offen bleiben
HOURS = range(7, 23)      # stündlicher Lauf der geplanten Aufgabe: 7:00–22:00 Berlin
FIRE_MARK = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "redaktion_fire"


def _cfg() -> dict:
    try:
        return json.loads(CFG.read_text())
    except Exception:  # noqa: BLE001
        return {}


def active() -> bool:
    """Erst aktiv, wenn die geplante Claude-Aufgabe eingerichtet ist (state/redaktion.json)."""
    return bool(_cfg().get("aktiv"))


def can_fire() -> bool:
    return bool(os.environ.get("CLAUDE_REDAKTION_TOKEN") and _cfg().get("routine_id"))


def _load() -> list[dict]:
    try:
        return json.loads(QUEUE.read_text())
    except Exception:  # noqa: BLE001
        return []


def _save(q: list[dict]) -> None:
    QUEUE.write_text(json.dumps(q[-200:], ensure_ascii=False, indent=2))


def next_slot(after: datetime) -> datetime:
    """Nächster stündlicher Start der geplanten Aufgabe (volle Stunde, 7–22 Uhr Berlin) ab `after`."""
    t = after.astimezone(BERLIN).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while t.hour not in HOURS:
        t += timedelta(hours=1)
    return t.astimezone(timezone.utc)


def expected_start(e: dict) -> datetime:
    queued = datetime.fromisoformat(e["queued"])
    if e.get("fire") == "requested":
        return queued
    return next_slot(queued)


def deadline(e: dict) -> datetime:
    return expected_start(e) + timedelta(minutes=GRACE_MIN)


def enqueue(day: str, kind: str, version: int, text: str, cats: list[str], fb: dict) -> dict:
    """Eintrag anlegen. Gibt den Eintrag zurück (fire="requested", wenn Claude sofort gestartet wird)."""
    q = _load()
    e = {"day": day, "kind": kind, "version": version, "text": text, "cats": list(cats),
         "queued": datetime.now(timezone.utc).isoformat(), "status": "open", "fallback_fb": fb, "nachtraege": []}
    if can_fire():
        e["fire"] = "requested"
        FIRE_MARK.write_text(f"{day} {kind}\n")
    q.append(e)
    _save(q)
    return e


def open_for(day: str, kind: str) -> bool:
    return any(e["day"] == day and e["kind"] == kind and e["status"] in ("open", "in_progress") for e in _load())


def add_note(day: str, kind: str, text: str, received: str) -> bool:
    """Telegram-Antwort an den laufenden Eintrag hängen (Claude liest sie vor der nächsten Version)."""
    q = _load()
    for e in reversed(q):
        if e["day"] == day and e["kind"] == kind and e["status"] in ("open", "in_progress"):
            e.setdefault("nachtraege", []).append({"text": text, "received": received, "gelesen": False})
            _save(q)
            return True
    return False


def start_hint(e: dict) -> str:
    """Kurzer Satz für die Telegram-Bestätigung, wann Claude anfängt."""
    if e.get("fire") == "requested":
        return "Claude startet jetzt"
    t = expected_start(e).astimezone(BERLIN)
    return f"Claude startet um ca. {t:%H:%M} Uhr"


def fallback(log=print) -> None:
    """Nicht abgeholte Einträge nach Ablauf der Frist an die automatische Pipeline übergeben."""
    q, now, changed = _load(), datetime.now(timezone.utc), False
    from .jobs import files
    for e in q:
        if e["status"] != "open" or now < deadline(e):
            continue
        if e["kind"] == "weekly":  # Wochenrückblick hat keine automatische Überarbeitung – bleibt für Claude offen
            continue
        fl = files(STATE / e["day"], e["kind"])
        if not fl["fb"].exists():
            fb = dict(e["fallback_fb"])
            extra = [n["text"] for n in e.get("nachtraege", [])]
            if extra:  # Nachträge nicht verlieren
                fb["text"] = " · ".join([fb.get("text", "")] + extra).strip(" ·")
            fl["fb"].write_text(json.dumps(fb, ensure_ascii=False))
        e["status"], changed = "fallback", True
        log(f"Redaktion: {e['day']} {e['kind']} nicht abgeholt → automatische Pipeline")
    if changed:
        _save(q)


def fire(log=print) -> int:
    """Geplante Claude-Aufgabe über ihren API-Auslöser starten (nur wenn in diesem Lauf etwas eingereiht wurde).
    Scheitert der Start, wird der Eintrag auf den stündlichen Lauf zurückgestellt (fire=failed)."""
    if not FIRE_MARK.exists():
        return 0
    which = FIRE_MARK.read_text().split()
    rid, tok = _cfg().get("routine_id", ""), os.environ.get("CLAUDE_REDAKTION_TOKEN", "")
    req = urllib.request.Request(
        f"https://api.anthropic.com/v1/claude_code/routines/{rid}/fire", method="POST",
        data=json.dumps({"text": f"Neuer Redaktions-Eintrag: {' '.join(which)}"}).encode(),
        headers={"Authorization": f"Bearer {tok}", "anthropic-version": "2023-06-01",
                 "anthropic-beta": "experimental-cc-routine-2026-04-01", "Content-Type": "application/json"})
    ok = False
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                ok = r.status == 200
                break
        except urllib.error.HTTPError as e:
            log(f"Claude-Start fehlgeschlagen: HTTP {e.code}")
            if e.code not in (429, 500, 503):
                break
        except Exception as e:  # noqa: BLE001
            log(f"Claude-Start fehlgeschlagen: {type(e).__name__}")
        import time
        time.sleep(10 * (attempt + 1))
    FIRE_MARK.unlink(missing_ok=True)
    if ok:
        log("Claude-Redaktion gestartet")
        return 0
    q = _load()
    for e in q:
        if e.get("fire") == "requested" and e["status"] == "open":
            e["fire"] = "failed"
    _save(q)
    try:
        from . import notify
        t = next_slot(datetime.now(timezone.utc)).astimezone(BERLIN)
        notify.send("⏳ Claude-Redaktion: Sofortstart nicht möglich",
                    f"Claude übernimmt beim nächsten regulären Lauf um ca. {t:%H:%M} Uhr.",
                    f"Claude-Redaktion startet um ca. {t:%H:%M} Uhr.")
    except Exception as e:  # noqa: BLE001
        log("Hinweis an Telegram fehlgeschlagen:", type(e).__name__)
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["fire"]:
        sys.exit(fire())
