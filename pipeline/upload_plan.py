"""Upload-Plan nach Telegram: Tabelle + je Termin ein Paket (Video DE/EN + fertige Texte).
Jeder Termin hat einen Hashtag (#Termin1 …): Antippen in der Tabelle springt per Chat-Suche direkt zum Paket."""
import html, json, subprocess, sys, tempfile
from pathlib import Path
from . import telegram
from .handover import ig_caption, cross_links, CHANNEL
from .ig_backlog import script

# (Tag, Art, YouTube-Zeit oder "", Instagram-Zeit, Termin-Text)
PLAN = [("2026-12-20", "explain", "So 20.12. 18:00", "So 20.12. 19:30"),
        ("2026-12-13", "explain", "", "Mo 21.12. 08:00"),
        ("2026-12-18", "threat", "", "Di 22.12. 08:00"),
        ("2026-12-19", "threat", "", "Mi 23.12. 08:00"),
        ("2026-12-19", "explain", "", "Do 24.12. 08:00"),
        ("2026-12-14", "explain", "", "Fr 25.12. 08:00"),
        ("2026-12-18", "explain", "", "Sa 26.12. 08:00")]
DONE = [("So 20.12. 12:00", "Behörden-Skandal: Uralt-Lücke verschwiegen")]


def _short(t: str) -> str:
    return t.split(" | ")[0]


def _videos(day: str, kind: str) -> Path:
    a = {v["key"]: v for v in json.loads(Path("state/archiv.json").read_text())["videos"]}
    tag = (a.get(f"{day}:{kind}") or {}).get("release", "").rstrip("/").rsplit("/", 1)[-1]
    tmp = Path(tempfile.mkdtemp())
    if tag:
        subprocess.run(["gh", "release", "download", tag, "-p", "*_de.mp4", "-p", "*_en.mp4", "-D", str(tmp)],
                       check=False, capture_output=True)
    return tmp


def table() -> str:
    rows = ["📅 <b>Upload-Plan</b>  (Hashtag antippen → springt zum Paket mit Video und Texten)", "",
            "✅ <b>Erledigt</b>"] + [f"• {w} · Instagram · {html.escape(t)}" for w, t in DONE] + ["", "🗓 <b>Offen</b>"]
    for i, (day, kind, yt, ig) in enumerate(PLAN, 1):
        t = _short(script(day, kind)["de"].get("title", ""))
        where = (f"▶️ YouTube {yt.split(' ', 2)[-1]} + 📸 Instagram {ig.split(' ', 2)[-1]}" if yt else "📸 Instagram " + ig.split(" ", 2)[-1])
        rows.append(f"<b>{ig.split(' ', 2)[0]} {ig.split(' ', 2)[1]}</b> · {where}\n   {html.escape(t)}  #Termin{i}")
    rows += ["", "🔁 <b>Ab Mo 21.12. täglich zusätzlich</b> (kommen wie gewohnt per Übergabe):",
             "• Bug des Tages: ▶️ YouTube 07:30 · 📸 Instagram 12:00",
             "• Erklärvideo: ▶️ YouTube 16:00 · 📸 Instagram 18:00"]
    return "\n".join(rows)


def main():
    telegram.send("📅 <b>Upload-Plan</b> – erst die Pakete je Termin, ganz unten die Übersicht.")
    for i, (day, kind, yt, ig) in enumerate(PLAN, 1):
        s = script(day, kind)
        telegram.send(f"📦 <b>#Termin{i}</b> · {html.escape(_short(s['de'].get('title', '')))}\n"
                      + (f"▶️ YouTube: {yt}\n" if yt else "▶️ YouTube: schon online\n") + f"📸 Instagram: {ig}")
        tmp = _videos(day, kind)
        for lang, flag in (("de", "🇩🇪"), ("en", "🇬🇧")):
            sl = s.get(lang) or {}
            vids = sorted(tmp.glob(f"*_{lang}.mp4"))
            if vids:
                telegram.send_file(vids[0], f"{flag} #Termin{i} · {html.escape(CHANNEL[lang])}", "video",
                                   name=f"Bitey_{day}_{kind}_{lang}.mp4")
            if yt:
                links = cross_links(lang, "youtube")
                desc = (sl.get("description", "") + (f"\n\n{links}" if links else "") + "\n\n" +
                        " ".join(sl.get("hashtags") or [])).strip()
                telegram.send(f"▶️ {flag} YouTube – Titel:")
                telegram.send(f"<code>{html.escape(sl.get('title', ''))}</code>")
                telegram.send(f"▶️ {flag} YouTube – Beschreibung:")
                telegram.send(f"<code>{html.escape(desc[:3900])}</code>")
            telegram.send(f"📸 {flag} Instagram – Beschreibung:")
            telegram.send(f"<code>{html.escape(ig_caption(sl, lang))}</code>")
    telegram.send(table())
    return 0


if __name__ == "__main__":
    sys.exit(main())
