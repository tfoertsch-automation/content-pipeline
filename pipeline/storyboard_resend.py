"""Storyboards von heute erneut senden (z. B. nach dem Raster-Fehler vom 26.12.: nur 1–3 Bilder sichtbar)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    from . import render, telegram
    from .produce import _domains
    local = datetime.now(ZoneInfo("Europe/Berlin"))
    day = local.strftime("%Y-%m-%d")
    d = ROOT / "state" / day
    for kind, pf, pat in (("threat", "production.json", "script_v{}.json"),
                          ("explain", "production_explain.json", "explain_script_v{}.json")):
        p = d / pf
        if not p.exists():
            continue
        pr = json.loads(p.read_text())
        last = (pr.get("versions") or [{}])[-1]
        if pr.get("status") != "awaiting_approval" or not last.get("storyboard"):
            continue
        v = last["version"]
        sf = d / pat.format(v)
        if not sf.exists():
            continue
        s = json.loads(sf.read_text())
        out = ROOT / "out" / day / kind / f"Storyboard_{kind}_v{v}_neu.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        render.storyboard(s["de"], "de", local.strftime("%d.%m.%Y"), _domains([x["url"] for x in s.get("sources", [])]), out)
        name = "Erklärvideo" if kind == "explain" else "Bug des Tages"
        telegram.send_file(out, f"🎬 <b>Storyboard {name} v{v} – vollständig neu gesendet</b>\n"
                           f"{s['de'].get('title', '')}\nVorher waren durch einen Fehler nur 1–3 Bilder zu sehen.\n\n"
                           "Auf dieses Bild <b>antworten</b>: <b>ok</b> = Video produzieren, sonst Änderungswunsch.",
                           "photo", ref={"kind": kind, "day": day})
        print("gesendet:", kind, v)


if __name__ == "__main__":
    main()
