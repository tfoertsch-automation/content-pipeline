"""Rendert das KEV-Short (1080x1920, 30 fps) aus Szenen, Wortzeiten und Stimme."""
from __future__ import annotations

import math
import subprocess
import wave
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from cairosvg.parser import Tree
from cairosvg.surface import PNGSurface

from . import mascot

W, H, FPS = 1080, 1920, 30
FONT = "Inter, DejaVu Sans, sans-serif"
G, R, A = mascot.G, mascot.R, mascot.A
LABELS = {"de": ("BUG DES TAGES", "Folge KEV für tägliche Security-News", "Quellen"),
          "en": ("BUG OF THE DAY", "Follow KEV for daily security news", "Sources")}
AMPEL_COL = {"rot": R, "gelb": A, "gruen": G}


def _rms_track(wav_path: str, n_frames: int) -> np.ndarray:
    with wave.open(wav_path, "rb") as w:
        sr, n, ch, sw = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    dtype = {2: np.int16, 4: np.int32}.get(sw, np.int16)
    a = np.frombuffer(raw, dtype=dtype).astype(np.float32)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    a /= np.iinfo(dtype).max
    hop = sr / FPS
    out = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = a[int(i * hop): int((i + 1) * hop)]
        if len(seg):
            out[i] = math.sqrt(float(np.mean(seg * seg)))
    if out.max() > 0:
        out = np.clip(out / (np.percentile(out, 95) + 1e-6), 0, 1)
    # glätten
    return np.convolve(out, np.ones(3) / 3, mode="same")


_MEASURE = None


def _text_w(text: str, size: float, bold: bool = True) -> float:
    """Echte Textbreite über Cairo (gleiche Schrift-Engine wie cairosvg)."""
    global _MEASURE
    import cairocffi as cairo
    if _MEASURE is None:
        _MEASURE = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10))
    _MEASURE.select_font_face("Inter", cairo.FONT_SLANT_NORMAL,
                              cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    _MEASURE.set_font_size(size)
    return _MEASURE.text_extents(text)[4]


def _chunks(words: list[dict], max_words: int = 3, max_chars: int = 20) -> list[list[dict]]:
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or sum(len(x["text"]) + 1 for x in cur) + len(w["text"]) > max_chars
                    or w["start"] - cur[-1]["end"] > 0.35):
            out.append(cur)
            cur = []
        cur.append(w)
        if w["text"].endswith((".", "!", "?", ":")):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _background(t: float, ampel: str) -> str:
    off = (t * 40) % 80
    lines = "".join(f'<line x1="0" y1="{y + off:.1f}" x2="{W}" y2="{y + off:.1f}"/>' for y in range(-80, H, 80))
    vlines = "".join(f'<line x1="{x}" y1="0" x2="{x}" y2="{H}"/>' for x in range(0, W + 1, 80))
    col = AMPEL_COL.get(ampel, A)
    return f'''<rect width="{W}" height="{H}" fill="url(#bg)"/>
<g stroke="#1d3550" stroke-width="1.5" opacity="0.55">{lines}{vlines}</g>
<ellipse cx="540" cy="1000" rx="520" ry="560" fill="url(#halo)"/>
<rect x="0" y="0" width="{W}" height="8" fill="{col}"/>'''


def _topbar(label: str, date: str, ampel: str) -> str:
    col = AMPEL_COL.get(ampel, A)
    return f'''<g font-family="{FONT}">
<text x="70" y="150" font-size="40" font-weight="800" fill="{G}" letter-spacing="3">KEV</text>
<text x="170" y="150" font-size="34" font-weight="700" fill="#9fb3c8" letter-spacing="2">· {escape(label)}</text>
<circle cx="{W-70-_text_w(date, 34)-34:.0f}" cy="138" r="13" fill="{col}"/>
<text x="{W-70}" y="150" text-anchor="end" font-size="34" font-weight="700" fill="#9fb3c8">{escape(date)}</text>
</g>'''


def _keyword(text: str, age: float, alarm: bool) -> str:
    if not text:
        return ""
    k = min(1.0, age / 0.22)
    scale = 0.82 + 0.18 * (1 - (1 - k) ** 3)
    size = 96
    while _text_w(text, size) > 900 and size > 50:
        size -= 4
    bw = _text_w(text, size) + 90
    bh = size + 70
    border = R if alarm else G
    return f'''<g opacity="{k:.2f}" transform="translate(540,410) scale({scale:.3f})">
<rect x="{-bw/2:.0f}" y="{-bh/2:.0f}" width="{bw:.0f}" height="{bh:.0f}" rx="26" fill="#0a1522" stroke="{border}" stroke-width="6"/>
<text x="0" y="{size*0.36:.0f}" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="{size}" fill="#ffffff">{escape(text)}</text>
</g>'''


def _subtitle(chunk: list[dict], t: float) -> str:
    if not chunk:
        return ""
    size = 72
    words = [w["text"] for w in chunk]
    space = _text_w(" ", size) * 1.1
    while sum(_text_w(x, size) for x in words) + space * (len(words) - 1) > 960 and size > 40:
        size -= 4
        space = _text_w(" ", size) * 1.1
    widths = [_text_w(x, size) for x in words]
    total = sum(widths) + space * (len(words) - 1)
    x = 540 - total / 2
    spans = []
    for w, wd in zip(chunk, widths):
        active = w["start"] <= t < w["end"] + 0.08
        spans.append(f'<text x="{x:.1f}" y="1455" font-family="{FONT}" font-weight="800" font-size="{size}" '
                     f'fill="{G if active else "#ffffff"}">{escape(w["text"])}</text>')
        x += wd + space
    bw = total + 70
    return (f'<rect x="{540-bw/2:.0f}" y="{1455-size:.0f}" width="{bw:.0f}" height="{size+44:.0f}" rx="22" '
            f'fill="#000000" opacity="0.55"/>' + "".join(spans))


def render(meta: dict, script: dict, lang: str, date: str, sources_line: str, out_path: Path) -> Path:
    label, outro, src_label = LABELS[lang]
    tail = 1.6
    total = meta["duration"] + tail
    n = int(total * FPS)
    talk = _rms_track(meta["audio"], n)
    chunks = _chunks(meta["words"])
    scenes = meta["scenes"]
    ampel = script.get("ampel", "gelb")
    cve, cvss = script.get("cve", "") or "", str(script.get("cvss", "") or "")
    defs = f'''<defs>{mascot.DEFS}
<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b1726"/><stop offset="1" stop-color="#132a42"/></linearGradient>
<radialGradient id="halo" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="{AMPEL_COL.get(ampel, G)}" stop-opacity="0.16"/><stop offset="1" stop-color="#0b1726" stop-opacity="0"/></radialGradient>
</defs>'''
    silent_video = out_path.with_suffix(".video.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", str(silent_video)], stdin=subprocess.PIPE)
    ci = 0
    for f in range(n):
        t = f / FPS
        sc = next((s for s in scenes if s["start"] <= t < s["end"] + 0.18), scenes[-1] if t > scenes[-1]["start"] else scenes[0])
        while ci < len(chunks) - 1 and t >= chunks[ci + 1][0]["start"]:
            ci += 1
        chunk = chunks[ci] if chunks and chunks[ci][0]["start"] - 0.05 <= t <= chunks[ci][-1]["end"] + 0.4 else []
        blink = (t % 3.7) < 0.12
        bob = 12 * math.sin(2 * math.pi * t / 2.4)
        rot = 1.5 * math.sin(2 * math.pi * t / 3.1)
        in_tail = t > meta["duration"]
        expr = "relief" if in_tail else sc["expression"]
        disp = "shield" if in_tail else sc["display"]
        parts = [_background(t, ampel), _topbar(label, date, ampel),
                 mascot.bug(540, 1000 + bob, 1.72, expression=expr, display=disp, cve=cve, cvss=cvss,
                            ampel=ampel, t=t, talk=float(talk[f]) if not in_tail else 0.0, blink=blink, rot=rot)]
        if in_tail:
            k = min(1.0, (t - meta["duration"]) / 0.3)
            parts.append(_keyword("Patch it.", t - meta["duration"], False))
            parts.append(f'<text x="540" y="1470" text-anchor="middle" font-family="{FONT}" font-weight="700" '
                         f'font-size="46" fill="#ffffff" opacity="{k:.2f}">{escape(outro)}</text>')
        else:
            parts.append(_keyword(sc.get("keyword", ""), t - sc["start"], sc["expression"] == "alarm"))
            parts.append(_subtitle(chunk, t))
        if sources_line:
            parts.append(f'<text x="540" y="1640" text-anchor="middle" font-family="{FONT}" font-size="28" '
                         f'fill="#6f88a3">{escape(src_label)}: {escape(sources_line)}</text>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
               f'{defs}{"".join(parts)}</svg>')
        surf = PNGSurface(Tree(bytestring=svg.encode()), None, 96)
        ff.stdin.write(bytes(surf.cairo.get_data()))
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("Video-Encoding fehlgeschlagen")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent_video), "-i", meta["audio"],
                    "-af", f"apad=pad_dur={tail}", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
                    "-movflags", "+faststart", str(out_path)], check=True)
    silent_video.unlink(missing_ok=True)
    return out_path


def preview(src: Path, dst: Path) -> Path:
    """Kleine Vorschau für die Freigabe-Mail (540x960, ~2–4 MB)."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", "scale=540:960",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "80k",
                    "-movflags", "+faststart", str(dst)], check=True)
    return dst


def thumbnail(src: Path, dst: Path, at: float = 1.0) -> Path:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", str(src), "-frames:v", "1",
                    "-vf", "scale=360:640", str(dst)], check=True)
    return dst
