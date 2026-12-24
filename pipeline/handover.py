"""Übergabe zum Hochladen (Stufe 1, bis der automatische Upload freigeschaltet ist):
nach deiner Freigabe schickt der Bot je Sprache das fertige Video in voller Qualität und die YouTube-Texte zum Kopieren."""
from __future__ import annotations

import html
import json
import subprocess
import tempfile
from pathlib import Path

from . import telegram
from .brand import social_platforms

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
    tag = f"#V{day[5:7]}{day[8:10]}{'b' if kind == 'threat' else 'e'}"
    telegram.send(f"📤 <b>Zum Hochladen: {name}</b>  {tag}\nJe Sprache folgen: Video, Titel, Beschreibung. "
                  f"Lange auf den Text drücken → Kopieren.\nWann auf welche Plattform: siehe angehefteten Upload-Plan (/plan).\n"
                  f"Beim Hochladen: „Nicht speziell für Kinder“, als Short.")
    for lang in ("de", "en"):
        s = script.get(lang) or {}
        vids = sorted(tmp.glob(f"*_{lang}.mp4"))
        flag = "🇩🇪" if lang == "de" else "🇬🇧"
        if vids:
            telegram.send_file(vids[0], f"{flag} {tag} Kanal: <b>{html.escape(CHANNEL[lang])}</b>", "video",
                               name=f"Bitey_{'Erklaer_' if kind == 'explain' else ''}{day}_{lang}.mp4")
        telegram.send(f"▶️ {flag} <b>YouTube</b> – Titel:")
        telegram.send(f"<code>{html.escape(s.get('title', ''))}</code>")
        links = cross_links(lang, "youtube")
        desc = (s.get("description", "") + (f"\n\n{links}" if links else "") + "\n\n" + " ".join(s.get("hashtags") or [])).strip()
        telegram.send(f"▶️ {flag} <b>YouTube</b> – Beschreibung:")
        telegram.send(f"<code>{html.escape(desc[:3900])}</code>")
        if s.get("cta_question"):  # gleiche Frage als erster Kommentar -> anheften (YouTube und Instagram)
            telegram.send(f"📌 {flag} Erster Kommentar zum Anheften:")
            telegram.send(f"<code>{html.escape(s['cta_question'])} 👇</code>")
        telegram.send(f"📸 {flag} <b>Instagram Reels</b> – Beschreibung:")
        telegram.send(f"<code>{html.escape(ig_caption(s, lang))}</code>")
        try:  # Instagram-Agent: Mehrwert-Kommentare für fremde Reels zum selben Thema
            from . import insta_agent
            ideas = insta_agent.comment_ideas(script, lang)
        except Exception:  # noqa: BLE001
            ideas = []
        if ideas:
            telegram.send(f"💬 {flag} Kommentar-Vorlagen für fremde Reels zu diesem Thema (Reichweite, ohne Eigenwerbung):")
            for c in ideas:
                telegram.send(f"<code>{html.escape(c)}</code>")
        if "tiktok" in social_platforms():
            telegram.send(f"🎵 {flag} <b>TikTok</b> – Titel/Beschreibung:")
            telegram.send(f"<code>{html.escape(tt_caption(s, lang))}</code>")


def _parts(s: dict, lang: str) -> tuple[str, str, str, list]:
    hook = s.get("title", "").split(" | ")[0]
    lead = (s.get("description", "").split("\n")[0])[:180]
    follow = "Folge für mehr! 🐞" if lang == "de" else "Follow for more! 🐞"
    return hook, lead, follow, (s.get("hashtags") or [])[:5]


def _tags(tags: list) -> str:
    seen, out = set(), []
    for t in tags:
        if t and t.lower() not in seen:
            seen.add(t.lower()); out.append(t)
    return " ".join(out)


# Instagram erlaubt höchstens 5 Hashtags: 1 themenspezifischer + 4 reichweitenstarke, zur Zielgruppe passende
IG_CORE = {"de": ["#cybersecurity", "#itsicherheit", "#hacker", "#datenschutz"],
           "en": ["#cybersecurity", "#hacking", "#infosec", "#techtips"]}
_GENERIC = {"#cybersecurity", "#itsicherheit", "#infosec", "#reels", "#hacker", "#hacking", "#datenschutz", "#techtips",
            "#security", "#itsecurity", "#cyber", "#fyp", "#shorts"}


def _topic_tag(s: dict) -> str:
    for t in s.get("hashtags") or []:
        tl = t.lower()
        if tl.startswith("#") and tl not in _GENERIC and not tl.startswith(("#bitey", "#cve")) and len(tl) > 3:
            return t.lower()
    return ""


def ig_tags(s: dict, lang: str) -> str:
    topic = _topic_tag(s)
    core = IG_CORE[lang]
    return " ".join(_tags(([topic] if topic else []) + core).split(" ")[:5])


def ig_caption(s: dict, lang: str) -> str:
    hook, lead, follow, base = _parts(s, lang)
    ig = cross_links(lang, "instagram")
    return f"{hook}\n\n{lead}\n\n{follow}" + (f"\n\n{ig}" if ig else "") + "\n\n" + ig_tags(s, lang)


def tt_caption(s: dict, lang: str) -> str:
    hook, lead, follow, base = _parts(s, lang)
    tt = cross_links(lang, "tiktok")
    return (f"{hook}\n\n{lead}\n\n{follow}" + (f"\n\n{tt}" if tt else "") + "\n\n" + _tags(
        base[:4] + ["#fyp", "#cybersecurity" if lang == "en" else "#itsicherheit"]))[:2200]

YT = {"de": "bitey_bug_de", "en": "bitey_bug_en"}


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
