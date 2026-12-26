"""Wochenrückblick „Security der Woche“ – langes Video (ca. 8–10 Min., 16:9) aus den freigegebenen Videos der Woche.

Warum: Ab 1.2.2027 braucht ein neuer Kanal für das YouTube-Partnerprogramm 8.000 Std. Wiedergabezeit (365 Tage)
oder 20 Mio. Shorts-Aufrufe (90 Tage). Lange Videos sind der realistische Weg; die Shorts verweisen darauf.

Ablauf (samstags, GitHub Actions):
  1. sammelt die freigegebenen Skripte der letzten 7 Tage (Bug des Tages + Bitey erklärt, inkl. Quellen),
  2. Gemini schreibt daraus ein Kapitel-Skript (nur Fakten aus den Skripten/Quellen) – Intro, je Thema ein Kapitel,
     Checkliste, Abschluss,
  3. je Kapitel: Stimme (gleiche Stimme wie die Shorts), Lesezeit-Agent, Rendern mit dem Bitey-Renderer,
     NEUE Grafik für jeden Satz (eine Szene pro Satz),
  4. setzt die Kapitel zusammen, baut 16:9 (unscharfer Hintergrund + Kapitel-Leiste links/rechts),
     Lautheit −14 LUFS, Rausch-Wächter am Ende,
  5. Thumbnail 1280×720, Titel, Beschreibung mit Kapitel-Zeitmarken → GitHub-Release + Telegram.
Zunächst nur Deutsch (höchste Werbeerlöse im DACH-Raum). Feedback in Telegram: „Rückblick: …“.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
STATE, OUT = ROOT / "state", ROOT / "out"
FONTS = ROOT / "assets" / "fonts"
BERLIN = ZoneInfo("Europe/Berlin")
PANEL_VISUALS = {"mascot", "flow", "compare", "list"}
W, H = 1920, 1080


def log(*a):
    print(*a, flush=True)


def _latest_script(d: Path, pattern: str) -> dict | None:
    files = sorted(d.glob(pattern), key=lambda p: int(re.sub(r"\D", "", p.stem.rsplit("_v", 1)[-1]) or 0))
    return json.loads(files[-1].read_text()) if files else None


def collect(today: datetime) -> list[dict]:
    """Freigegebene Videos der letzten 7 Tage."""
    items = []
    for i in range(7, 0, -1):
        day = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        d = STATE / day
        for kind, pf, pat in (("threat", "production.json", "script_v*.json"),
                              ("explain", "production_explain.json", "explain_script_v*.json")):
            p = d / pf
            if not p.exists():
                continue
            pr = json.loads(p.read_text())
            if pr.get("status") not in ("approved", "done", "uploaded"):
                continue
            v = (pr.get("versions") or [{}])[-1].get("version")
            f = d / (pat.replace("*", str(v))) if v else None
            s = json.loads(f.read_text()) if f and f.exists() else _latest_script(d, pat)
            if not s or not s.get("de"):
                continue
            de = s["de"]
            items.append({"day": day, "kind": kind, "title": de.get("title", ""),
                          "text": " ".join(sc.get("text", "") for sc in de.get("scenes", []) if sc.get("visual") != "cta"),
                          "affected": de.get("affected") or [], "fixed": de.get("fixed") or [],
                          "mitigations": de.get("mitigations") or [], "cve": de.get("cve", ""),
                          "sources": [{"n": x.get("n"), "url": x.get("url"), "title": x.get("title", "")}
                                      for x in (s.get("sources") or [])][:8]})
    return items


SCHEMA = """{
 "title": "YouTube-Titel, max. 70 Zeichen, Neugier + Nutzen, z. B. 'Diese 5 Sicherheitslücken betreffen dein Handy (KW 52)'",
 "thumb_text": "Thumbnail-Text, max. 4 Wörter, GROSS lesbar",
 "description": "3–4 Sätze, worum es geht; KEINE Zeitmarken (kommen automatisch)",
 "hashtags": ["#cybersecurity", "#itsicherheit", "..."],
 "chapters": [
   {"title": "Kapitelname, max. 28 Zeichen",
    "scenes": [{"text": "GENAU EIN gesprochener Satz", "keyword": "Überschrift 1–4 Wörter, max. 24 Zeichen",
                "visual": "mascot|flow|compare|list", "steps": ["nur bei flow, 3 Schritte"],
                "columns": [{"title": "", "subtitle": "", "points": ["", ""]}],
                "list_title": "nur bei list", "items": ["nur bei list, max. 4"],
                "display": "alert|shield|question|kev", "expression": "neutral|alarm|relief|skeptic"}]}
 ]
}"""


def write_script(items: list[dict], kw: int) -> dict:
    from . import llm, vorbild
    prompt = f"""Du bist Chefautor des YouTube-Kanals „Bitey - Security erklärt“ (Maskottchen Bitey, ein Roboter-Käfer,
erklärt IT-Sicherheit für Laien, per du, ruhig, präzise, ohne Panik). Schreibe das Skript für das LANGE Video
„Security der Woche“ (Kalenderwoche {kw}) auf Deutsch, Ziel 1.050–1.250 gesprochene Wörter (ca. 8–10 Minuten).

AUFBAU (Kapitel) – als COUNTDOWN der Themen (Muster erfolgreicher Listen-Videos, 26.12.):
1. „Intro“ (25–40 s): Startet mit einem Problem, das der Zuschauer kennt („Du bekommst jede Woche Update-Hinweise und
   weißt nicht, welcher wirklich wichtig ist …“), dann das Versprechen (z. B. „die 5 Lücken der Woche, die dich
   wirklich betreffen – und was du in 2 Minuten dagegen tust“), dann ein offener Bogen: „Die gefährlichste habe ich
   mir bis zum Schluss aufgehoben.“ Danach EIN kurzer Abo-Satz. Kein „Hallo und willkommen“.
   Die Themen-Kapitel heißen „Platz 5: …“, „Platz 4: …“ usw. bis „Platz 1: …“ (gefährlichstes zuletzt).
   Jedes Themen-Kapitel folgt DEMSELBEN festen Ablauf: Was ist passiert → Betrifft es dich? → Was du jetzt tust →
   „Biteys Einschätzung“: wie gefährlich wirklich (ehrlich, auch „halb so wild, wenn …“).
   Vor Platz 1 ein kurzer Musterbruch: „Ist dir aufgefallen, was alle bisherigen Lücken gemeinsam haben?“ + 1 Satz Erkenntnis.
2. Höchstens 5 Themen-Kapitel (Countdown) für die wichtigsten Themen (zuerst, was die meisten Zuschauer betrifft; Erklär-
   Themen passend einbauen, z. B. „Zero-Day“ als Erklärung im Kapitel zur passenden Lücke). Alle übrigen Themen in
   EIN Kapitel „Kurz gemeldet“ (je Thema 1–2 Sätze inkl. was tun). Pro Themen-Kapitel:
   Was ist passiert, wen trifft es, wie funktioniert es (einfach erklärt, ein Alltagsvergleich), was genau tun
   (ALLE Fix-Versionen inkl. älterer Geräte/Versionszweige, wenn vorhanden), kurze Einordnung.
3. „Deine Checkliste“: die konkreten Schritte der Woche als Liste (max. 4 Punkte pro list-Szene).
4. „Zum Schluss“: Frage an die Zuschauer für die Kommentare, Abo-Hinweis, Verweis auf die täglichen Shorts.
   Letzter Satz: „Know the bite. Sleep tight.“

REGELN:
- GENAU EIN Satz pro Szene, damit für jeden Satz eine neue Grafik kommt. Grafik-Szenen (flow/compare/list) in jedem
  Themen-Kapitel mindestens zweimal; nie mehr als 2 mascot-Szenen hintereinander.
- Was in einer Grafik steht, wird im Satz gesagt. Fachbegriffe sofort erklären.
- NUR Fakten aus den VIDEOS DER WOCHE unten (sie sind geprüft). Nichts erfinden, keine neuen Zahlen.
- Kein Wort doppelt erklären; jedes Kapitel bringt etwas Neues. Spannungsbogen: am Kapitelende kurz auf das nächste
  Thema neugierig machen.
- Terminal-/Angriffs-Details nur symbolisch, keine Anleitung.
{vorbild.lessons_text(15)}

VIDEOS DER WOCHE:
{json.dumps(items, ensure_ascii=False)}

Antworte NUR als JSON nach diesem Schema:
{SCHEMA}"""
    data, _ = llm.generate_json(prompt)
    out = _clean(data)
    for _ in range(2):  # Länge und Aufbau absichern (Probelauf 25.12.: nur 866 Wörter, kein Intro)
        words = sum(len(x["text"].split()) for ch in out["chapters"] for x in ch["scenes"])
        intro = bool(out["chapters"]) and "intro" in out["chapters"][0]["title"].lower()
        if words >= MIN_WORDS and intro:
            break
        fix = []
        if words < MIN_WORDS:
            fix.append(f"Das Skript hat nur {words} Wörter – erweitere auf 1.050–1.250 Wörter: mehr Erklärung, wie es "
                       "funktioniert, Alltagsvergleiche, Einordnung und konkrete Schritte in den Themen-Kapiteln "
                       "(nur Fakten aus den VIDEOS DER WOCHE, nichts erfinden).")
        if not intro:
            fix.append("Das erste Kapitel MUSS „Intro“ heißen (Hook + Ausblick, 25–40 s).")
        data, _ = llm.generate_json(prompt + "\n\nBISHERIGES SKRIPT:\n" + json.dumps(out, ensure_ascii=False)
                                    + "\n\nÜBERARBEITE ES: " + " ".join(fix))
        cand = _clean(data)
        if cand["chapters"]:
            out = cand
    return out


MIN_WORDS = 1000


def _clean(d: dict) -> dict:
    chs = []
    for ch in d.get("chapters") or []:
        scs = []
        for sc in ch.get("scenes") or []:
            t = str(sc.get("text", "")).strip()
            if not t:
                continue
            v = sc.get("visual") if sc.get("visual") in PANEL_VISUALS else "mascot"
            s = {"text": t, "keyword": str(sc.get("keyword", ""))[:24], "visual": v,
                 "display": sc.get("display") or "shield", "expression": sc.get("expression") or "neutral"}
            if v == "flow":
                s["steps"] = [str(x)[:28] for x in (sc.get("steps") or []) if str(x).strip()][:3]
            if v == "list":
                s["list_title"] = str(sc.get("list_title", ""))[:28]
                s["items"] = [str(x)[:34] for x in (sc.get("items") or []) if str(x).strip()][:4]
            if v == "compare":
                s["columns"] = [{"title": str(c.get("title", ""))[:20], "subtitle": str(c.get("subtitle", ""))[:20],
                                 "points": [str(p)[:26] for p in (c.get("points") or []) if str(p).strip()][:3]}
                                for c in (sc.get("columns") or [])][:2]
            if ((v == "list" and not s.get("items")) or (v == "flow" and len(s.get("steps", [])) < 2)
                    or (v == "compare" and (len(s.get("columns", [])) < 2
                                            or not all(c["points"] for c in s.get("columns", []))))):
                s["visual"] = "mascot"
            scs.append(s)
        if scs:
            chs.append({"title": str(ch.get("title", ""))[:28], "scenes": scs})
    return {"title": str(d.get("title", ""))[:90], "thumb_text": str(d.get("thumb_text", ""))[:40],
            "description": str(d.get("description", "")), "hashtags": [str(h) for h in (d.get("hashtags") or [])][:8],
            "chapters": chs}


def _fmt(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def _side_png(path: Path, chapter: str, idx: int, total: int, kw: int) -> None:
    """Seitenleisten für 16:9: links Kapitel, rechts Kanal (transparentes PNG)."""
    import cairosvg
    esc = html.escape
    words, lines, cur = chapter.split(), [], ""
    for w in words:
        if len(cur + " " + w) > 14 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    tl = "".join(f'<text x="80" y="{470 + i * 78}" font-family="Inter" font-weight="800" font-size="66" fill="#ffffff">'
                 f'{esc(l)}</text>' for i, l in enumerate(lines[:4]))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">
<text x="80" y="380" font-family="Inter" font-weight="700" font-size="34" fill="#4fc3f7">KAPITEL {idx}/{total}</text>{tl}
<rect x="80" y="{500 + len(lines[:4]) * 78}" width="120" height="8" rx="4" fill="#4fc3f7"/>
<text x="1840" y="440" text-anchor="end" font-family="Inter" font-weight="800" font-size="46" fill="#ffffff">Security</text>
<text x="1840" y="500" text-anchor="end" font-family="Inter" font-weight="800" font-size="46" fill="#ffffff">der Woche</text>
<text x="1840" y="560" text-anchor="end" font-family="Inter" font-weight="600" font-size="32" fill="#9fb3c8">KW {kw} · @bitey_bug_de</text>
</svg>"""
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(path))


def thumbnail(path: Path, text: str, kw: int) -> None:
    import cairosvg
    from . import mascot
    words = text.upper().split()
    half = (len(words) + 1) // 2
    l1, l2 = " ".join(words[:half]), " ".join(words[half:])
    from .render import _text_w
    size = 150
    while max(_text_w(l1, size), _text_w(l2, size)) > 720 and size > 70:  # Text darf das Maskottchen nicht berühren
        size -= 4
    pill = f"KW {kw} · RÜCKBLICK"
    pw = _text_w(pill, 46) + 64
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">
<defs><radialGradient id="g" cx="0.7" cy="0.5" r="0.8"><stop offset="0" stop-color="#16324a"/><stop offset="1" stop-color="#070d14"/></radialGradient></defs>
<rect width="1280" height="720" fill="url(#g)"/>
<rect x="0" y="0" width="1280" height="14" fill="#ff3b3b"/>
<text x="60" y="300" font-family="Inter" font-weight="800" font-size="{size}" fill="#ffffff">{html.escape(l1)}</text>
<text x="60" y="{300 + size + 10}" font-family="Inter" font-weight="800" font-size="{size}" fill="#ffd23f">{html.escape(l2)}</text>
<rect x="60" y="560" width="{pw:.0f}" height="84" rx="18" fill="#4fc3f7"/>
<text x="92" y="618" font-family="Inter" font-weight="800" font-size="46" fill="#071018">{pill}</text>
<g transform="translate(1065 380) scale(0.95) translate(-1065 -380)">{mascot.bug(1065, 380, 1.0, expression="alarm", display="alert", ampel="rot")}</g>
</svg>"""
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(path))


def produce(dry: bool = False) -> dict:
    from . import tts, lesezeit, render, endnoise
    from .qa import loudness_gain
    now = datetime.now(BERLIN)
    kw = now.isocalendar()[1]
    items = collect(now)
    if len(items) < 2:
        log(f"Wochenrückblick: nur {len(items)} freigegebene Videos – übersprungen")
        return {"ok": False, "reason": "zu wenige Videos"}
    log(f"Wochenrückblick KW {kw}: {len(items)} Videos")
    sc = write_script(items, kw)
    tag = f"woche-{now.year}-kw{kw:02d}"
    sdir = STATE / "weekly"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / f"{tag}.json").write_text(json.dumps(sc, ensure_ascii=False, indent=2))
    words = sum(len(s["text"].split()) for ch in sc["chapters"] for s in ch["scenes"])
    log(f"Skript: {len(sc['chapters'])} Kapitel, {words} Wörter")
    work = OUT / "weekly" / tag
    work.mkdir(parents=True, exist_ok=True)
    date_h = now.strftime("%d.%m.%Y")
    src_line = " · ".join(sorted({re.sub(r"^https?://(www\.)?", "", s["url"] or "").split("/")[0]
                                  for it in items for s in it["sources"] if s.get("url")}))[:120]
    parts, marks, t0 = [], [], 0.0
    for i, ch in enumerate(sc["chapters"], 1):
        cdir = work / f"ch{i:02d}"
        meta = tts.synthesize(ch["scenes"], "de", cdir, max_speech=10_000)
        meta = lesezeit.apply(meta, log=log)
        script = {"format": "explain", "title": ch["title"], "scenes": ch["scenes"], "loop": True, "ampel": "gelb"}
        mp4 = render.render(meta, script, "de", date_h, src_line, cdir / f"ch{i:02d}.mp4")
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(mp4)], capture_output=True, text=True).stdout or 0)
        png = cdir / "side.png"
        _side_png(png, ch["title"], i, len(sc["chapters"]), kw)
        parts.append((Path(mp4), png, t0, t0 + dur))
        marks.append((t0, ch["title"]))
        log(f"Kapitel {i}/{len(sc['chapters'])} „{ch['title']}“: {dur:.0f} s")
        t0 += dur
    # zusammensetzen (vertikal), dann 16:9 mit Seitenleisten
    lst = work / "parts.txt"
    lst.write_text("".join(f"file '{p[0]}'\n" for p in parts))
    vert = work / "vertical.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(vert)], check=True)
    inputs = ["-i", str(vert)] + sum((["-i", str(p[1])] for p in parts), [])
    fc = ("[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=24:2,eq=brightness=-0.32[bg];"
          "[0:v]scale=-2:1080[fg];[bg][fg]overlay=(W-w)/2:0[v0]")
    for k, p in enumerate(parts, 1):
        fc += f";[v{k-1}][{k}:v]overlay=0:0:enable='between(t,{p[2]:.2f},{p[3]:.2f})'[v{k}]"
    final = work / f"Bitey_Security_der_Woche_KW{kw:02d}_de.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc, "-map", f"[v{len(parts)}]",
                    "-map", "0:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final)], check=True)
    loudness_gain(final, log=log)
    nb = endnoise.voice_end(final)
    if nb:
        endnoise.soften_tail(final, nb)
    thumb = work / f"Thumbnail_KW{kw:02d}.png"
    thumbnail(thumb, sc["thumb_text"] or "Security der Woche", kw)
    chapters_txt = "\n".join(f"{_fmt(t)} {n}" for t, n in marks)
    desc = (f"{sc['description']}\n\nKapitel:\n{chapters_txt}\n\nDie Videos der Woche als Shorts auf @bitey_bug_de.\n\n"
            "Quellen:\n" + "\n".join(sorted({s['url'] for it in items for s in it['sources'] if s.get('url')}))[:2500]
            + "\n\n" + " ".join(sc["hashtags"]))
    (work / "beschreibung.txt").write_text(desc)
    total = t0
    log(f"Fertig: {_fmt(total)} Min., {len(parts)} Kapitel")
    res = {"ok": True, "tag": tag, "title": sc["title"], "duration": total, "file": str(final), "thumb": str(thumb),
           "description": desc, "chapters": marks}
    from .produce import release
    if dry:  # Probelauf: nur als Test-Release ablegen, nichts an Telegram
        res["release"] = release(tag + "-test", f"TEST Security der Woche KW {kw}",
                                 [final, thumb, work / "beschreibung.txt"], sc["title"])
        return res
    url = release(tag, f"Security der Woche KW {kw}", [final, thumb, work / "beschreibung.txt"], sc["title"])
    res["release"] = url
    _send(res, kw)
    return res


def _send(res: dict, kw: int) -> None:
    from . import telegram
    if not telegram.enabled():
        return
    telegram.send(f"🎬 <b>Wochenrückblick KW {kw} fertig</b> ({_fmt(res['duration'])} Min.)\n"
                  f"Video (zu groß für Telegram) zum Herunterladen: {html.escape(res.get('release', ''))}\n"
                  "Hochladen als normales YouTube-Video (kein Short) auf <b>Bitey - Security erklärt</b>, "
                  "Thumbnail unten verwenden. Änderungswünsche: Nachricht mit „Rückblick: …“.")
    try:
        telegram.send_file(Path(res["thumb"]), "🖼 Thumbnail", "photo")
    except Exception as e:  # noqa: BLE001
        log("Thumbnail nicht gesendet:", e)
    telegram.send("▶️ <b>Titel:</b>")
    telegram.send(f"<code>{html.escape(res['title'])}</code>")
    telegram.send("▶️ <b>Beschreibung (mit Kapiteln):</b>")
    telegram.send(f"<code>{html.escape(res['description'][:3900])}</code>")


if __name__ == "__main__":
    out = produce(dry=os.environ.get("WEEKLY_DRY") == "1")
    print(json.dumps({k: v for k, v in out.items() if k != "description"}, ensure_ascii=False, default=str)[:1500])
    if os.environ.get("WEEKLY_DRY") == "1" and out.get("file"):
        shutil.copy(out["file"], ROOT / "out" / "weekly_preview.mp4")
