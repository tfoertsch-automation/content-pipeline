"""Einstellungen per Telegram (/pause, /weiter, /nur_bug, /einstellungen). Stimme, Maskottchen und Stil bleiben fest im Code."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

FILE = Path(__file__).resolve().parent.parent / "state" / "settings.json"
BERLIN = ZoneInfo("Europe/Berlin")


def load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def save(s: dict) -> None:
    FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2))


def today() -> date:
    return datetime.now(BERLIN).date()


def paused(d: date | None = None) -> bool:
    until = load().get("pause_until")
    return bool(until) and (d or today()).isoformat() <= until


def nur_bug(day: str) -> bool:
    s = load()
    return bool(s.get("nur_bug_immer")) or day in (s.get("nur_bug_tage") or [])


def set_pause(days: int) -> str:
    s = load()
    until = today() + timedelta(days=max(1, days) - 1)
    s["pause_until"] = until.isoformat()
    save(s)
    return until.strftime("%d.%m.%Y")


def resume() -> None:
    s = load()
    s.pop("pause_until", None)
    save(s)


def set_nur_bug(day: str, immer: bool = False, aus: bool = False) -> None:
    s = load()
    if aus:
        s["nur_bug_immer"] = False
        s["nur_bug_tage"] = [x for x in (s.get("nur_bug_tage") or []) if x != day]
    elif immer:
        s["nur_bug_immer"] = True
    else:
        s["nur_bug_tage"] = sorted(set((s.get("nur_bug_tage") or []) + [day]))[-30:]
    save(s)


def summary() -> str:
    s = load()
    d = today().isoformat()
    pause = (f"⏸ Pause bis {datetime.fromisoformat(s['pause_until']).strftime('%d.%m.%Y')} – kein Briefing, keine Videos"
             if paused() else "▶️ läuft (täglich Briefing um ca. 5 Uhr)")
    nb = ("nur Bug des Tages (dauerhaft)" if s.get("nur_bug_immer") else
          "heute nur Bug des Tages" if d in (s.get("nur_bug_tage") or []) else "Bug des Tages + Erklärvideo")
    try:
        soc = json.loads((FILE.parent / "social.json").read_text())
        kan = ", ".join(f"{k.upper()}: @{v}" for k, v in soc.items() if isinstance(v, str) and v)[:200] or "–"
    except Exception:  # noqa: BLE001
        kan = "–"
    return ("<b>Einstellungen</b>\n"
            f"Status: {pause}\n"
            f"Videos: {nb}\n"
            "Stimme: Charon (fest) · Maskottchen: Bitey (fest)\n"
            f"Kanäle: {kan}\n\n"
            "<code>/pause 3</code> – 3 Tage aussetzen · <code>/weiter</code> – wieder starten\n"
            "<code>/nur_bug</code> – heute ohne Erklärvideo · <code>/nur_bug immer</code> · <code>/nur_bug aus</code>")
