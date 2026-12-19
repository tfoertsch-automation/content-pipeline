"""Übergabe zum Hochladen (Stufe 1, bis der automatische Upload freigeschaltet ist):
nach deiner Freigabe schickt der Bot je Sprache das fertige Video in voller Qualität und die YouTube-Texte zum Kopieren."""
from __future__ import annotations

import html
import json
import subprocess
import tempfile
from pathlib import Path

from . import telegram

CHANNEL = {"de": "Bitey - Security erklärt", "en": "Bitey - Bug Security of the Day"}
WHEN = {"threat": "heute 7:30 Uhr (bzw. sofort, falls schon später)", "explain": "heute 16:00 Uhr (bzw. sofort, falls schon später)"}


def send(kind: str, day: str, prod: dict, script: dict) -> None:
    if not telegram.enabled():
        return
    rel = prod["versions"][-1].get("release", "")
    tag = rel.rstrip("/").rsplit("/", 1)[-1]
    tmp = Path(tempfile.mkdtemp())
    if tag:
        subprocess.run(["gh", "release", "download", tag, "-p", "*_de.mp4", "-p", "*_en.mp4", "-D", str(tmp)],
                       check=False, capture_output=True)
    name = "Erklärvideo" if kind == "explain" else "Bug des Tages"
    telegram.send(f"📤 <b>Zum Hochladen: {name}</b>\nJe Sprache folgen: Video, Titel, Beschreibung. "
                  f"Lange auf den Text drücken → Kopieren.\nEmpfohlene Veröffentlichung: {WHEN[kind]}.\n"
                  f"Beim Hochladen: „Nicht speziell für Kinder“, als Short.")
    for lang in ("de", "en"):
        s = script.get(lang) or {}
        vids = sorted(tmp.glob(f"*_{lang}.mp4"))
        flag = "🇩🇪" if lang == "de" else "🇬🇧"
        if vids:
            telegram.send_file(vids[0], f"{flag} Kanal: <b>{html.escape(CHANNEL[lang])}</b>", "video",
                               name=f"Bitey_{'Erklaer_' if kind == 'explain' else ''}{day}_{lang}.mp4")
        telegram.send(f"<code>{html.escape(s.get('title', ''))}</code>")
        desc = (s.get("description", "") + "\n\n" + " ".join(s.get("hashtags") or [])).strip()
        telegram.send(f"<code>{html.escape(desc[:3900])}</code>")
        # Tipp aus dem MarcIt-Video: dieselben Videos zusätzlich auf Instagram Reels / TikTok (kostenlos, mehr Reichweite)
        tags = " ".join((s.get("hashtags") or [])[:5] + (["#reels", "#cybersecurity"] if lang == "en"
                                                           else ["#reels", "#itsicherheit"]))
        short = (s.get("title", "").split(" | ")[0] + "\n\n" + (s.get("description", "").split("\n")[0])[:180]
                 + ("\n\nFolge für mehr! 🐞" if lang == "de" else "\n\nFollow for more! 🐞") + "\n\n" + tags)
        telegram.send(f"📱 {flag} Instagram Reels / TikTok (optional):\n<code>{html.escape(short)}</code>")
