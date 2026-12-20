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
        telegram.send(f"▶️ {flag} <b>YouTube</b> – Titel:\n<code>{html.escape(s.get('title', ''))}</code>")
        links = cross_links(lang, "youtube")
        desc = (s.get("description", "") + (f"\n\n{links}" if links else "") + "\n\n" + " ".join(s.get("hashtags") or [])).strip()
        telegram.send(f"▶️ {flag} <b>YouTube</b> – Beschreibung:\n<code>{html.escape(desc[:3900])}</code>")
        # Dieselben Videos zusätzlich auf Instagram Reels und TikTok, je Plattform mit Verweis auf die anderen Kanäle
        hook = s.get("title", "").split(" | ")[0]
        lead = (s.get("description", "").split("\n")[0])[:180]
        follow = "Folge für mehr! 🐞" if lang == "de" else "Follow for more! 🐞"
        base = (s.get("hashtags") or [])[:5]
        ig = cross_links(lang, "instagram")
        ig_txt = f"{hook}\n\n{lead}\n\n{follow}" + (f"\n\n{ig}" if ig else "") + "\n\n" + " ".join(
            base + ["#reels", "#cybersecurity" if lang == "en" else "#itsicherheit"])
        telegram.send(f"📸 {flag} <b>Instagram Reels</b> – Beschreibung:\n<code>{html.escape(ig_txt)}</code>")
        tt = cross_links(lang, "tiktok")
        tt_txt = f"{hook}\n\n{lead}\n\n{follow}" + (f"\n\n{tt}" if tt else "") + "\n\n" + " ".join(
            base[:4] + ["#fyp", "#cybersecurity" if lang == "en" else "#itsicherheit"])
        telegram.send(f"🎵 {flag} <b>TikTok</b> – Titel/Beschreibung:\n<code>{html.escape(tt_txt[:2200])}</code>")


YT = {"de": "bitey-bug-de", "en": "bitey-bug-en"}


def cross_links(lang: str, platform: str) -> str:
    """Verweise auf die jeweils anderen Kanäle – nur auf Plattformen, die schon existieren (per /kanal gesetzt)."""
    from .brand import social_handle, social_platforms
    h = social_handle(lang).lstrip("@")
    plats = social_platforms() if h else []
    de = lang == "de"
    if platform == "youtube":
        rows = [f"Instagram: https://instagram.com/{h}"] * ("instagram" in plats) + \
               [f"TikTok: https://tiktok.com/@{h}"] * ("tiktok" in plats)
        return (("📲 Bitey auch auf\n" if de else "📲 Bitey is also on\n") + "\n".join(rows)) if rows else ""
    if platform == "instagram":  # Links in Instagram-Beschreibungen sind nicht klickbar → Namen nennen
        return (f"▶️ Mehr Videos auf YouTube: @{YT[lang]}" if de else f"▶️ More on YouTube: @{YT[lang]}") + \
               (f"\n🎵 TikTok: @{h}" if "tiktok" in plats else "")
    if platform == "tiktok":
        return f"▶️ YouTube: @{YT[lang]}" + (f" · 📸 Instagram: @{h}" if "instagram" in plats else "")
    return ""
