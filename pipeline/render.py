"""Rendert das KEV-Short (1080x1920, 30 fps) aus Szenen, Wortzeiten und Stimme."""
from __future__ import annotations

import os

import math
import re
import subprocess
import wave
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from cairosvg.parser import Tree
from cairosvg.surface import PNGSurface

from . import mascot
from . import scenes as anal

W, H, FPS = 1080, 1920, 30
FONT = "Inter, DejaVu Sans, sans-serif"
G, R, A = mascot.G, mascot.R, mascot.A
LABELS = {"de": ("BUG DES TAGES", "Folge Bitey für tägliche Security-News", "Quellen"),
          "en": ("BUG OF THE DAY", "Follow Bitey for daily security news", "Sources")}
FIX_LABEL = {"de": "UPDATE AUF", "en": "UPDATE TO"}
PANEL_TITLES = {"de": {"terminal": "kev@sandbox:~ (symbolisch)", "versions": "BETROFFEN",
                       "mitigations": "GEGENMASSNAHMEN"},
                "en": {"terminal": "kev@sandbox:~ (illustrative)", "versions": "AFFECTED",
                       "mitigations": "MITIGATION"}}
MONO = "DejaVu Sans Mono, monospace"
AMPEL_COL = {"rot": R, "gelb": A, "gruen": G}
CY = "#4fc3f7"  # Akzentfarbe "KEV erklärt"
EXPLAIN_LABELS = {"de": ("ERKLÄRT", "Folge Bitey – jeden Tag ein Security-Thema", "Quellen", "Wieder was gelernt."),
                  "en": ("EXPLAINS", "Follow Bitey – one security topic a day", "Sources", "Now you know.")}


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


_SUB_STOP = {"im", "in", "am", "an", "auf", "aus", "bei", "mit", "nach", "von", "vom", "zu", "zum", "zur", "für", "über",
             "unter", "per", "durch", "gegen", "ohne", "um", "und", "oder", "aber", "der", "die", "das", "den", "dem",
             "des", "ein", "eine", "einen", "einem", "einer", "kein", "keine", "dein", "deine", "the", "a", "an", "of",
             "to", "for", "with", "from", "on", "at", "by", "and", "or", "your", "this", "that"}


def _chunks(words: list[dict], max_words: int = 3, max_chars: int = 20) -> list[list[dict]]:
    """Untertitel-Häppchen: an Satzzeichen trennen, nie auf Artikel/Präposition/Bindewort enden."""
    out, cur = [], []
    words = [w for w in words if any(c.isalnum() for c in w["text"])]  # "–" etc. nicht einblenden
    for w in words:
        if cur and (len(cur) >= max_words or sum(len(x["text"]) + 1 for x in cur) + len(w["text"]) > max_chars
                    or w["start"] - cur[-1]["end"] > 0.35):
            carry = []
            while len(cur) > 1 and cur[-1]["text"].lower().strip(".,:;!?") in _SUB_STOP:
                carry.insert(0, cur.pop())  # "Cisco im" -> "Cisco" | "im Visier"
            out.append(cur)
            cur = carry
        cur.append(w)
        if w["text"].endswith((".", "!", "?", ":")):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


PUNCH_EVERY, PUNCH_ZOOM, PUNCH_EASE = 2.6, 1.045, 0.22


# Sicherheitsabstand Bitey ↔ Untertitel (Redaktion 24.12.: Untertitel „und folg Bitey.“ lag über dem Maskottchen,
# in Bitey-Szenen verdeckte er die Beine). Der Untertitel-Kasten beginnt bei SUB_TOP (Schrift 72 px); Bitey reicht mit
# Beinen 205 Einheiten × Skalierung unter seinen Mittelpunkt, dazu Wippen (±12 px) und Punch-in-Zoom (104,5 %).
SUB_TOP = 1455 - 72
MASCOT_Y = 960  # Bitey-Szenen: Mitte (vorher 1000 → Beine im Untertitel)
SUB_GAP = 24
# Redaktion 02.01.2027 (Erklärvideo v3): Bildprüfung meldete bei 40–80 px Abstand „Untertitel überlagert die Beine“,
# weil der Untertitel-Kasten direkt unter Bitey hing → in Bitey-, Vergleichs- und Abo-Szenen (Platz nach oben frei)
# deutlich sichtbarer Abstand. Analogie-Szenen behalten SUB_GAP, dort sitzen die Beschriftungen direkt über Bitey.
SUB_GAP_WIDE = 64


def mascot_bottom(my: float, ms: float, zoom: float = PUNCH_ZOOM, bob: float = 12) -> float:
    """Unterkante von Bitey im ungünstigsten Fall (Wippen, Punch-in-Zoom um 960, leichte Drehung)."""
    return 960 + (my + bob + 205 * ms - 960) * zoom + 6


CHIP_Y, CHIP_H = 510, 70  # CVE-Schild unter der Überschrift (Kasten endet bei ~493)
CHIP_CLEAR = 36  # Mindestabstand Antennenspitze ↔ Unterkante CVE-Schild (Redaktion 26.12., v4)
MASCOT_TOP = 201  # Antennenspitze über dem Mittelpunkt (Einheiten × Skalierung, gemessen inkl. Drehung)


def mascot_fit_below(my: float, ms: float, top_limit: float, zoom: float = PUNCH_ZOOM, bob: float = 12) -> tuple[float, float]:
    """Bitey zwischen CVE-Schild und Untertitel einpassen (Redaktion 26.12.: Antennen ragten ins CVE-Schild):
    erst nach unten schieben, nur wenn der Platz nicht reicht, minimal verkleinern."""
    top = 960 + (my - bob - MASCOT_TOP * ms - 960) * zoom - 6
    if top >= top_limit:
        return my, ms
    avail = (SUB_TOP - SUB_GAP) - top_limit
    if ((MASCOT_TOP + 205) * ms + 2 * bob) * zoom + 12 > avail:  # Höhe exakt wie mascot_bottom (Unterkante 205)
        ms = ((avail - 12) / zoom - 2 * bob) / (MASCOT_TOP + 205)
    return 960 + (top_limit + 6 - 960) / zoom + bob + MASCOT_TOP * ms, ms


def mascot_clear_y(my: float, ms: float, zoom: float = PUNCH_ZOOM, bob: float = 12, gap: float = SUB_GAP) -> float:
    """Mittelpunkt so weit anheben, dass Bitey mit `gap` Abstand über dem Untertitel endet."""
    over = mascot_bottom(my, ms, zoom, bob) - (SUB_TOP - gap)
    return my - over / zoom if over > 0 else my


DRIFT_ZOOM = 0.035
ANALOGY_CLEAR = 30  # Abstand Antennenspitze ↔ Unterkante Analogie-Grafik (Redaktion 02.01.2027)


def _punch(age: float) -> float:
    """Zoomstufe in einer Bitey-Szene: 0–2,6 s normal, dann sanft auf 104,5 %, nach weiteren 2,6 s zurück …"""
    k = int(age // PUNCH_EVERY)
    if k == 0:
        return 1.0
    a = min(1.0, (age - k * PUNCH_EVERY) / PUNCH_EASE)
    a = a * a * (3 - 2 * a)
    frm, to = (1.0, PUNCH_ZOOM) if k % 2 else (PUNCH_ZOOM, 1.0)
    return frm + (to - frm) * a


def _sfx_track(times: list[float], total: float, path: Path, sr: int = 48000) -> Path:
    """Leise, selbst erzeugte Übergangsgeräusche (kein Lizenzthema): weiches Whoosh je Szenenwechsel."""
    out = np.zeros(int(total * sr) + sr, dtype=np.float32)
    n = int(0.28 * sr)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n).astype(np.float32)
    # Rauschen weich filtern (gleitender Mittelwert) und mit Glocken-Hüllkurve formen
    k = 24
    noise = np.convolve(noise, np.ones(k) / k, mode="same")
    env = np.sin(np.linspace(0, np.pi, n)) ** 2
    whoosh = (noise * env).astype(np.float32)
    whoosh *= 10 ** (-27 / 20) / (np.abs(whoosh).max() + 1e-9)
    for t in times:
        i = int(max(0.0, t - 0.12) * sr)
        out[i:i + n] += whoosh[: len(out) - i]
    import wave
    pcm = (np.clip(out, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def _background(t: float, ampel: str, accent: str | None = None) -> str:
    off = (t * 40) % 80
    lines = "".join(f'<line x1="0" y1="{y + off:.1f}" x2="{W}" y2="{y + off:.1f}"/>' for y in range(-80, H, 80))
    vlines = "".join(f'<line x1="{x}" y1="0" x2="{x}" y2="{H}"/>' for x in range(0, W + 1, 80))
    col = accent or AMPEL_COL.get(ampel, A)
    return f'''<rect width="{W}" height="{H}" fill="url(#bg)"/>
<g stroke="#1d3550" stroke-width="1.5" opacity="0.55">{lines}{vlines}</g>
<ellipse cx="540" cy="1000" rx="520" ry="560" fill="url(#halo)"/>
<rect x="0" y="0" width="{W}" height="8" fill="{col}"/>'''


def _topbar(label: str, date: str, ampel: str, accent: str | None = None) -> str:
    col = accent or AMPEL_COL.get(ampel, A)
    lab_col = accent or "#9fb3c8"
    return f'''<g font-family="{FONT}">
<text x="70" y="150" font-size="40" font-weight="800" fill="{G}" letter-spacing="3">BITEY</text>
<text x="{70 + _text_w("BITEY", 40) + 30:.0f}" y="150" font-size="34" font-weight="700" fill="{lab_col}" letter-spacing="2">· {escape(label)}</text>
<circle cx="{W-70-_text_w(date, 34)-34:.0f}" cy="138" r="13" fill="{col}"/>
<text x="{W-70}" y="150" text-anchor="end" font-size="34" font-weight="700" fill="#9fb3c8">{escape(date)}</text>
</g>'''


def _keyword(text: str, age: float, alarm: bool, accent: str = G) -> str:
    if not text:
        return ""
    k = min(1.0, age / 0.22)
    scale = 0.82 + 0.18 * (1 - (1 - k) ** 3)
    size = 96
    while _text_w(text, size) > 900 and size > 50:
        size -= 4
    bw = _text_w(text, size) + 90
    bh = size + 70
    border = R if alarm else accent
    return f'''<g opacity="{k:.2f}" transform="translate(540,410) scale({scale:.3f})">
<rect x="{-bw/2:.0f}" y="{-bh/2:.0f}" width="{bw:.0f}" height="{bh:.0f}" rx="26" fill="#0a1522" stroke="{border}" stroke-width="6"/>
<text x="0" y="{size*0.36:.0f}" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="{size}" fill="#ffffff">{escape(text)}</text>
</g>'''


def _subtitle(chunk: list[dict], t: float, accent: str = G) -> str:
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
                     f'fill="{accent if active else "#ffffff"}">{escape(w["text"])}</text>')
        x += wd + space
    bw = total + 70
    return (f'<rect x="{540-bw/2:.0f}" y="{1455-size:.0f}" width="{bw:.0f}" height="{size+44:.0f}" rx="22" '
            f'fill="#000000" opacity="0.55"/>' + "".join(spans))


def _cve_chip(cve: str, cvss: str, ampel: str) -> str:
    if not cve:
        return ""
    txt = cve.upper() + (f"  ·  CVSS {cvss}" if cvss else "")
    size = 44
    w = _text_w(txt, size) * 1.12 + 70
    col = AMPEL_COL.get(ampel, A)
    return (f'<rect x="{540-w/2:.0f}" y="{CHIP_Y}" width="{w:.0f}" height="{CHIP_H}" rx="35" fill="#06140c" stroke="{col}" stroke-width="4"/>'
            f'<text x="540" y="{CHIP_Y + 51}" text-anchor="middle" font-family="{MONO}" font-weight="bold" font-size="{size}" '
            f'fill="{col}">{escape(txt)}</text>')


def _nrm(x: str) -> str:
    return re.sub(r"[^0-9a-zäöüß]+", "", x.lower())


def _keys(item: str) -> list[str]:
    vers = re.findall(r"\d+(?:\.\d+)+", item)
    if vers:
        return [_nrm(v) for v in vers]
    stop = {"update", "updates", "auf", "nicht", "alle", "sofort", "prüfen", "umsetzen", "einspielen", "the", "and"}
    # kurze Kürzel mit Ziffer oder in Großbuchstaben („2FA“, „SMS“, „VPN“) zählen mit – 27.12.: „2FA per App oder
    # Passkey“ erschien erst beim letzten langen Wort „Passkey“, 0,5 s vor Szenenende, und war nicht lesbar
    return [_nrm(w) for w in re.split(r"[\s/–-]+", item)
            if _nrm(w) not in stop and (len(_nrm(w)) >= 5 or (len(_nrm(w)) >= 3 and (re.search(r"\d", w) or w.isupper())))]


def reveal_times(sc: dict, words: list[dict], items: list[str], sequential: bool) -> list[float]:
    """Zeit (relativ zum Szenenstart), zu der ein Listeneintrag erscheint: wenn er gesprochen wird."""
    ws = [w for w in words if sc["start"] - 0.05 <= w["start"] <= sc["end"] + 0.1]
    out: list = []
    last = sc["start"]
    for it in items:
        keys = _keys(it)
        hit = None
        for w in ws:
            if sequential and w["start"] < last - 0.01:
                continue
            nw = _nrm(w["text"])
            if nw and any(k and (k in nw or nw in k and len(nw) >= 3) for k in keys):
                hit = w["start"]
                break
        out.append(hit)
        if hit is not None:
            last = hit
    dur = max(0.5, sc["end"] - sc["start"])
    n = len(items)
    for i, v in enumerate(out):  # nicht gefunden -> gleichmäßig über die Szene verteilen
        if v is None:
            out[i] = sc["start"] + dur * (i + 0.5) / (n + 0.5)
    return [max(0.0, v - sc["start"] - 0.1) for v in out]


_STOP4 = {"und", "oder", "auf", "für", "mit", "the", "and", "for", "with", "from", "dein", "deine", "eine", "einen",
          "nicht", "your", "über", "beim", "dann", "zuerst", "first", "erst"}


def _keys4(item: str) -> list[str]:
    """Alle Wörter ab 4 Zeichen (außer Füllwörter) – das erste davon im Text löst die Einblendung aus."""
    ks = [_nrm(w) for w in re.split(r"[\s/–-]+", item)]
    ks = [k for k in ks if len(k) >= 4 and k not in _STOP4]
    return ks or [_nrm(item)]


def reveal_keys(sc: dict, words: list[dict], keylists: list[list[str]], ordered: bool) -> list[float]:
    """Wie reveal_times, aber mit eigenen Schlüsselwörtern (auch kurze wie 'CVSS'); ordered = aufsteigend erzwingen."""
    ws = [w for w in words if sc["start"] - 0.05 <= w["start"] <= sc["end"] + 0.1]
    out: list = []
    for keys in keylists:
        keys = [k for k in keys if k]
        hit = next((w["start"] for w in ws if (nw := _nrm(w["text"])) and
                    any(k == nw or (len(k) >= 4 and (k in nw or (nw in k and len(nw) >= 4))) for k in keys)), None)
        out.append(hit)
    dur = max(0.5, sc["end"] - sc["start"])
    n = len(keylists)
    for i, v in enumerate(out):
        if v is None:
            out[i] = sc["start"] + dur * (i + 0.5) / (n + 0.5)
    rel = [max(0.0, v - sc["start"] - 0.1) for v in out]
    if ordered:
        for i in range(1, len(rel)):
            rel[i] = max(rel[i], rel[i - 1] + 0.3)
    return rel


def _explain_panel(kind: str, sc: dict, lang: str, age: float, p: float, accent: str) -> str:
    if p <= 0.01:
        return ""
    dy = (1 - p) * 40
    rv = sc.get("_reveal") or []
    k_of = lambda i: min(1.0, max(0.0, (age - (rv[i] if i < len(rv) else 0.3 + i * 0.6)) / 0.25))  # noqa: E731
    out = [f'<g opacity="{p:.2f}" transform="translate(0,{dy:.1f})">']
    if kind == "flow":
        steps = sc.get("steps") or []
        n = max(1, len(steps))
        bh, gap, x0, bw = 112, 30, 70, 940  # groß und volle Breite (Lesbarkeit auf dem Handy)
        y = 600
        shown = [k_of(i) for i in range(len(steps))]
        active = max((i for i, k in enumerate(shown) if k > 0.5), default=-1)
        for i, st in enumerate(steps):
            k = shown[i]
            if k <= 0:
                break
            fill = "#0f2f45" if i == active else "#0a1522"
            size = 52
            while _text_w(st, size) > bw - 150 and size > 32:
                size -= 2
            out.append(f'<g opacity="{k:.2f}">'
                       f'<rect x="{x0}" y="{y}" width="{bw}" height="{bh}" rx="20" fill="{fill}" stroke="{accent}" '
                       f'stroke-width="{5 if i == active else 3}"/>'
                       f'<circle cx="{x0+56}" cy="{y+bh/2}" r="34" fill="{accent}"/>'
                       f'<text x="{x0+52}" y="{y+bh/2+12}" text-anchor="middle" font-family="{FONT}" font-weight="800" '
                       f'font-size="34" fill="#0a1522">{i+1}</text>'
                       f'<text x="{x0+112}" y="{y+bh/2+size*0.36:.0f}" font-family="{FONT}" font-weight="700" font-size="{size}" '
                       f'fill="#ffffff">{escape(st)}</text></g>')
            if i < len(steps) - 1 and i + 1 < len(shown) and shown[i + 1] > 0:
                ax = x0 + 52
                out.append(f'<path d="M{ax} {y+bh+4} L{ax} {y+bh+gap-6} M{ax-10} {y+bh+gap-16} L{ax} {y+bh+gap-4} '
                           f'L{ax+10} {y+bh+gap-16}" stroke="{accent}" stroke-width="5" fill="none" '
                           f'stroke-linecap="round" opacity="{shown[i+1]:.2f}"/>')
            y += bh + gap
    elif kind == "compare":
        # Lesbarkeit (Nutzer-Reklamation 23.12.): jeder Punkt eigene Zeile, große Schrift, Zeile wächst mit
        cols = sc.get("columns") or []
        x0, w, y, gap = 70, 940, 540, 20
        for i, c in enumerate(cols):
            pts = [str(x) for x in (c.get("points") or [])[:3]]
            rh = 128 + 56 * max(1, len(pts))
            k = k_of(i)
            if k <= 0:
                y += rh + gap
                continue
            title, sub = c.get("title", ""), c.get("subtitle", "")
            tsize = 50
            while _text_w(title, tsize) > w - 420 and tsize > 32:
                tsize -= 2
            ssize = 34
            while _text_w(sub, ssize) > 360 and ssize > 24:
                ssize -= 2
            psize = 44
            while any(_text_w("• " + p_, psize) > w - 80 for p_ in pts) and psize > 30:
                psize -= 2
            body = "".join(f'<text x="{x0+40}" y="{y+150+56*j}" font-family="{FONT}" font-weight="700" '
                           f'font-size="{psize}" fill="#ffffff">• {escape(p_)}</text>' for j, p_ in enumerate(pts))
            out.append(f'<g opacity="{k:.2f}"><rect x="{x0}" y="{y}" width="{w}" height="{rh}" rx="22" fill="#0a1522" '
                       f'stroke="{accent}" stroke-width="4"/>'
                       f'<text x="{x0+40}" y="{y+70}" font-family="{FONT}" font-weight="800" '
                       f'font-size="{tsize}" fill="{accent}">{escape(title)}</text>'
                       f'<text x="{x0+w-40}" y="{y+66}" text-anchor="end" font-family="{FONT}" font-weight="600" '
                       f'font-size="{ssize}" fill="#9fb3c8">{escape(sub)}</text>{body}</g>')
            y += rh + gap
    elif kind == "list":
        items = sc.get("items") or []
        x0, y0, w = 70, 640, 940
        h = 130 + 90 * max(1, len(items))
        out.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="22" fill="#0a1522" stroke="{accent}" stroke-width="4"/>'
                   f'<text x="{x0+40}" y="{y0+72}" font-family="{FONT}" font-weight="800" font-size="40" fill="{accent}" '
                   f'letter-spacing="2">{escape((sc.get("list_title") or "").upper())}</text>'
                   f'<rect x="{x0+40}" y="{y0+92}" width="{w-80}" height="3" fill="{accent}" opacity="0.5"/>')
        y = y0 + 170
        for i, it in enumerate(items):
            k = k_of(i)
            if k <= 0:
                break
            size = 52
            while _text_w(it, size) > w - 170 and size > 32:
                size -= 2
            out.append(f'<g opacity="{k:.2f}"><text x="{x0+44}" y="{y}" font-family="{FONT}" font-weight="800" '
                       f'font-size="52" fill="{accent}">{i+1}.</text><text x="{x0+110}" y="{y}" font-family="{FONT}" '
                       f'font-weight="700" font-size="{size}" fill="#ffffff">{escape(it)}</text></g>')
            y += 90
    out.append("</g>")
    return "".join(out)


def _person(x: float, y: float, col: str, hood: bool = False, k: float = 1.0) -> str:
    """Einfache Figur (Fußpunkt x/y). hood = Angreifer mit Kapuze."""
    head = (f'<path d="M{x-26} {y-118} Q{x} {y-170} {x+26} {y-118} L{x+22} {y-96} L{x-22} {y-96} Z" fill="{col}"/>'
            f'<circle cx="{x}" cy="{y-112}" r="16" fill="#0a1522"/>' if hood else
            f'<circle cx="{x}" cy="{y-118}" r="22" fill="{col}"/>')
    return (f'<g opacity="{k:.2f}"><rect x="{x-26}" y="{y-92}" width="52" height="70" rx="22" fill="{col}"/>'
            f'<rect x="{x-20}" y="{y-30}" width="14" height="30" rx="6" fill="{col}"/>'
            f'<rect x="{x+6}" y="{y-30}" width="14" height="30" rx="6" fill="{col}"/>{head}</g>')


def _doors_panel(sc: dict, age: float, dur: float, p: float, accent: str) -> str:
    """Bildliche Analogie: Gebäude mit bewachtem Haupteingang und Hintertür.

    mode normal: Besucher wird am Haupteingang geprüft (Haken) und darf rein.
    mode bypass: Angreifer meidet den Haupteingang und schlüpft durch die offene Hintertür.
    mode locked: Hintertür ist verriegelt (Update), Angreifer prallt ab."""
    d = sc.get("doors") or {}
    mode = d.get("mode", "bypass")
    rv = sc.get("_reveal") or []
    lab = lambda i: min(1.0, max(0.0, (age - (rv[i] if i < len(rv) else 0.2 + i * 0.5)) / 0.3))  # noqa: E731
    gy, bx0, bx1, by0 = 1000, 300, 960, 690          # Boden, Gebäude
    mdx, bdx = 520, 860                                 # Haupttür / Hintertür (Mitte)
    RED, GRN = "#ff5a5f", "#4caf50"
    out = [f'<g opacity="{p:.2f}" transform="translate(0,{(1-p)*40:.1f})">']
    # Gebäude
    out.append(f'<rect x="{bx0}" y="{by0}" width="{bx1-bx0}" height="{gy-by0}" rx="14" fill="#0e2034" stroke="{accent}" stroke-width="4"/>'
               f'<path d="M{bx0-20} {by0+4} L{(bx0+bx1)/2} {by0-90} L{bx1+20} {by0+4} Z" fill="#0a1522" stroke="{accent}" stroke-width="4"/>'
               f'<line x1="60" y1="{gy}" x2="1020" y2="{gy}" stroke="#2c4a66" stroke-width="5"/>')
    inside = d.get("inside", "")
    if inside:
        size = 34
        while _text_w(inside, size) > 420 and size > 22:
            size -= 2
        out.append(f'<text x="{(bx0+bx1)/2}" y="{by0-14}" text-anchor="middle" font-family="{FONT}" font-weight="800" '
                   f'font-size="{size}" fill="#ffffff" opacity="{lab(2):.2f}">{escape(inside)}</text>')
    # Haupttür mit Kontrollposten
    out.append(f'<rect x="{mdx-60}" y="{gy-190}" width="120" height="190" rx="10" fill="#183a5a" stroke="{accent}" stroke-width="4"/>'
               f'<circle cx="{mdx+38}" cy="{gy-95}" r="7" fill="{accent}"/>')
    # Wächter-Schild links der Tür
    shx, shy = mdx - 130, gy - 150
    out.append(f'<path d="M{shx} {shy-40} L{shx+38} {shy-26} L{shx+38} {shy+10} Q{shx+38} {shy+42} {shx} {shy+58} '
               f'Q{shx-38} {shy+42} {shx-38} {shy+10} L{shx-38} {shy-26} Z" fill="{accent}" opacity="0.9"/>')
    # Hintertür (unbewacht)
    open_ = mode != "locked"
    door_col = RED if mode == "bypass" else ("#2c4a66" if mode == "normal" else GRN)
    out.append(f'<rect x="{bdx-45}" y="{gy-150}" width="90" height="150" rx="8" fill="#0a1522" stroke="{door_col}" '
               f'stroke-width="4" stroke-dasharray="{"10 8" if open_ else "0"}"/>')
    if open_:
        glow = 0.35 + 0.25 * math.sin(age * 5) if mode == "bypass" else 0.25
        out.append(f'<path d="M{bdx-45} {gy-150} L{bdx+10} {gy-135} L{bdx+10} {gy-12} L{bdx-45} {gy}" fill="#1d3b57"/>'
                   f'<rect x="{bdx+12}" y="{gy-146}" width="30" height="144" fill="#ffd54f" opacity="{glow:.2f}"/>')
    else:
        out.append(f'<rect x="{bdx-22}" y="{gy-88}" width="44" height="36" rx="6" fill="{GRN}"/>'
                   f'<path d="M{bdx-13} {gy-88} L{bdx-13} {gy-102} Q{bdx} {gy-122} {bdx+13} {gy-102} L{bdx+13} {gy-88}" '
                   f'stroke="{GRN}" stroke-width="7" fill="none"/>')
    # Beschriftungen unter dem Boden
    for i, (txt, x, col) in enumerate(((d.get("main", ""), mdx - 40, accent), (d.get("back", ""), bdx, door_col))):
        if not txt:
            continue
        size = 34
        while _text_w(txt, size) > 330 and size > 22:
            size -= 2
        out.append(f'<text x="{x}" y="{gy+52}" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="{size}" '
                   f'fill="{col}" opacity="{lab(i):.2f}">{escape(txt)}</text>')
    chk = d.get("check", "")
    if chk:
        size = 30
        while _text_w(chk, size) > 360 and size > 20:
            size -= 2
        out.append(f'<text x="{shx-60}" y="{shy-60}" text-anchor="start" font-family="{FONT}" font-weight="700" '
                   f'font-size="{size}" fill="#9fb3c8" opacity="{lab(0):.2f}">{escape(chk)}</text>')
    # Figur und Bewegung (über die Szene verteilt, Start nach erster Einblendung)
    t0 = (rv[0] if rv else 0.3) + 0.2
    span = max(1.2, dur - t0 - 0.6)
    q = min(1.0, max(0.0, (age - t0) / span))
    if mode == "normal":
        # zum Posten, kurz warten (Prüfung), dann durch die Haupttür
        if q < 0.45:
            x, k = 110 + (shx + 60 - 110) * (q / 0.45), 1.0
        elif q < 0.7:
            x, k = shx + 60, 1.0
        else:
            x, k = shx + 60 + (mdx - shx - 60) * min(1, (q - 0.7) / 0.2), max(0.0, 1 - (q - 0.9) / 0.1)
        out.append(_person(x, gy, GRN, k=k))
        if q >= 0.45:
            out.append(f'<g opacity="{min(1, (q - 0.45) / 0.08):.2f}"><circle cx="{shx}" cy="{shy-110}" r="34" fill="{GRN}"/>'
                       f'<path d="M{shx-16} {shy-110} L{shx-4} {shy-96} L{shx+18} {shy-124}" stroke="#ffffff" '
                       f'stroke-width="8" fill="none" stroke-linecap="round"/></g>')
    else:
        # Angreifer kommt von der anderen Seite und meidet den Haupteingang komplett
        x_start, x_door = 1060, bdx + 10
        out.append(f'<path d="M{x_start} {gy-20} L{x_door+40} {gy-20}" stroke="{RED}" stroke-width="5" '
                   f'stroke-dasharray="14 12" fill="none" opacity="{0.6*min(1, q*4):.2f}"/>')
        if mode == "bypass":
            qq = min(1.0, q / 0.75)
            x = x_start + (x_door - x_start) * qq
            k = min(1.0, q * 8) * max(0.0, 1 - (q - 0.8) / 0.15)
        else:
            qq = min(1.0, q / 0.65)
            x = x_start + (x_door + 60 - x_start) * qq
            if q > 0.65:  # abprallen
                x += 40 * math.sin(min(1, (q - 0.65) / 0.25) * math.pi)
            k = min(1.0, q * 8)
        y = gy
        out.append(_person(x, y, RED, hood=True, k=k))
        if mode == "bypass" and q > 0.3:  # Wächter merkt nichts
            out.append(f'<text x="{shx}" y="{shy-90}" text-anchor="middle" font-family="{FONT}" font-weight="800" '
                       f'font-size="60" fill="#9fb3c8" opacity="{min(1, (q - 0.3) / 0.1):.2f}">?</text>')
        if mode == "locked" and q > 0.7:
            out.append(f'<g opacity="{min(1, (q - 0.7) / 0.1):.2f}"><circle cx="{bdx+70}" cy="{gy-200}" r="34" fill="{RED}"/>'
                       f'<path d="M{bdx+56} {gy-214} L{bdx+84} {gy-186} M{bdx+84} {gy-214} L{bdx+56} {gy-186}" '
                       f'stroke="#ffffff" stroke-width="8" stroke-linecap="round"/></g>')
    out.append("</g>")
    return "".join(out)


CTA_LABELS = {"de": ("Like", "ABONNIEREN", "ABONNIERT", "Kommentar"), "en": ("Like", "SUBSCRIBE", "SUBSCRIBED", "Comment")}


def _pop(age: float, at: float) -> tuple[float, float]:
    """(Sichtbarkeit 0..1, Skalierung mit kleinem Überschwinger) für ein Element, das bei `at` Sekunden erscheint."""
    x = (age - at) / 0.35
    if x <= 0:
        return 0.0, 0.6
    if x >= 1:
        return 1.0, 1.0
    return min(1.0, x * 1.6), 0.6 + 0.4 * x + 0.25 * math.sin(math.pi * x)


def _cta_panel(lang: str, age: float, dur: float, p: float, accent: str) -> str:
    """Abschluss-Aufruf: Like, Abo, Kommentar – nacheinander passend zum gesprochenen Satz animiert."""
    like_l, sub_l, subbed_l, com_l = CTA_LABELS[lang]
    t_like, t_sub, t_com = dur * 0.18, dur * 0.34, dur * 0.55
    out = [f'<g opacity="{p:.2f}">']
    # Like
    a, k = _pop(age, t_like)
    on = age > t_like + 0.5
    col = "#3ea6ff" if on else "#ffffff"
    out.append(f'<g opacity="{a:.2f}" transform="translate(250,770) scale({k:.3f})">'
               f'<circle r="118" fill="#0e2034" stroke="{col}" stroke-width="7"/>'
               f'<path d="M-52 -6 h26 v74 h-26 z" fill="{col}"/>'
               f'<path d="M-16 -6 L12 -62 Q22 -80 36 -70 Q46 -62 40 -42 L32 -14 H62 Q80 -14 78 6 L68 54 Q64 70 46 70 H-16 Z" fill="{col}"/>'
               f'<text y="178" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="40" fill="#ffffff">{like_l}</text>')
    if on and age < t_like + 1.6:  # "+1" steigt auf
        u = (age - t_like - 0.5) / 1.1
        out.append(f'<text x="70" y="{-90 - 70 * u:.0f}" font-family="{FONT}" font-weight="800" font-size="46" '
                   f'fill="#3ea6ff" opacity="{max(0.0, 1 - u):.2f}">+1</text>')
    out.append('</g>')
    # Abo-Knopf mit Glocke
    a, k = _pop(age, t_sub)
    on = age > t_sub + 0.6
    wig = math.sin((age - t_sub - 0.6) * 18) * 14 * max(0.0, 1 - (age - t_sub - 0.6) / 1.2) if on else 0
    fill, txt, tcol = ("#3a4756", subbed_l + " ✓", "#d7e0ea") if on else ("#e53935", sub_l, "#ffffff")
    out.append(f'<g opacity="{a:.2f}" transform="translate(540,1100) scale({k:.3f})">'
               f'<rect x="-250" y="-62" width="500" height="124" rx="62" fill="{fill}"/>'
               f'<text x="-30" y="16" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="44" fill="{tcol}">{escape(txt)}</text>'
               f'<g transform="translate(190,0) rotate({wig:.1f} 0 -30)">'
               f'<path d="M-24 18 V-6 Q-24 -34 0 -38 Q24 -34 24 -6 V18 L32 26 H-32 Z" fill="{tcol}"/>'
               f'<circle cy="34" r="8" fill="{tcol}"/></g></g>')
    # Kommentar-Blase mit Tipp-Punkten
    a, k = _pop(age, t_com)
    out.append(f'<g opacity="{a:.2f}" transform="translate(830,770) scale({k:.3f})">'
               f'<path d="M-110 -80 H110 Q130 -80 130 -60 V40 Q130 60 110 60 H-20 L-70 105 L-60 60 H-110 Q-130 60 -130 40 V-60 Q-130 -80 -110 -80 Z" '
               f'fill="#0e2034" stroke="{accent}" stroke-width="7"/>')
    for i in range(3):
        b = 0.5 + 0.5 * math.sin(age * 7 - i * 0.9)
        out.append(f'<circle cx="{-50 + 50 * i}" cy="{-10 - 12 * b:.1f}" r="16" fill="#ffffff" opacity="{0.45 + 0.55 * b:.2f}"/>')
    out.append(f'<text y="178" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="40" fill="#ffffff">{com_l}</text></g>')
    from .brand import social_handle
    handle = social_handle(lang)
    if handle:  # nur eingeblendet, nicht gesprochen; ohne Plattform-Logos
        a, k = _pop(age, t_com + 0.9)
        w = _text_w(handle, 46) + 90
        out.append(f'<g opacity="{a:.2f}" transform="translate(540,560) scale({k:.3f})">'
                   f'<rect x="{-w / 2:.0f}" y="-46" width="{w:.0f}" height="92" rx="46" fill="#0e2034" stroke="{accent}" stroke-width="5"/>'
                   f'<text y="16" text-anchor="middle" font-family="{FONT}" font-weight="800" font-size="46" fill="#ffffff">{escape(handle)}</text></g>')
    out.append('</g>')
    return "".join(out)


def _panel(kind: str, sc: dict, script: dict, lang: str, age: float, dur: float, p: float) -> str:
    if p <= 0.01:
        return ""
    x0, y0, w, h = 70, 640, 940, 500
    fixed = (script.get("fixed") or [])[:6] if kind == "versions" else []
    many = len(fixed) > 3  # viele Fix-Versionen: betroffene Zeilen kürzen, Update-Liste enger
    n_aff = 2 if many else 4
    fl_h = 46 if many else 52
    n_items = len((script.get("affected") or [])[:n_aff]) if kind == "versions" else 0
    if fixed:
        # Höhe so, dass Liste + Update-Box untereinander passen
        h = 170 + max(0, n_items - 1) * 62 + 40 + 62 + fl_h * len(fixed) + 40
    dy = (1 - p) * 40
    title = PANEL_TITLES[lang][kind]
    out = [f'<g opacity="{p:.2f}" transform="translate(0,{dy:.1f})">']
    if kind == "terminal":
        out.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="22" fill="#05110a" stroke="{G}" stroke-width="4"/>'
                   f'<rect x="{x0}" y="{y0}" width="{w}" height="62" rx="22" fill="#0d2418"/>'
                   f'<rect x="{x0}" y="{y0+40}" width="{w}" height="22" fill="#0d2418"/>'
                   f'<circle cx="{x0+36}" cy="{y0+31}" r="10" fill="{R}"/><circle cx="{x0+68}" cy="{y0+31}" r="10" fill="{A}"/>'
                   f'<circle cx="{x0+100}" cy="{y0+31}" r="10" fill="{G}"/>'
                   f'<text x="{x0+130}" y="{y0+42}" font-family="{MONO}" font-size="28" fill="#7fbf98">{escape(title)}</text>')
        lines = sc.get("lines") or []
        fs = 40
        longest = max((len(l) for l in lines), default=1)
        while longest * fs * 0.61 > w - 90 and fs > 26:
            fs -= 2
        total_chars = sum(len(l) for l in lines) or 1
        typed = int(total_chars * min(1.0, age / max(0.8, dur * 0.75)))
        y = y0 + 130
        for line in lines:
            show = line[:max(0, typed)]
            typed -= len(line)
            if not show and typed < 0:
                break
            col = R if line.lstrip().startswith(("[!]", "!", "ERR", "[x]")) else (A if line.lstrip().startswith((">", "[*]", "#")) else G)
            out.append(f'<text x="{x0+40}" y="{y}" font-family="{MONO}" font-weight="bold" font-size="{fs}" fill="{col}">{escape(show)}</text>')
            y += int(fs * 1.75)
        if int(age * 2.5) % 2 == 0:
            out.append(f'<rect x="{x0+40}" y="{min(y, y0+h-60)-36}" width="22" height="40" fill="{G}" opacity="0.8"/>')
    else:
        items = sc.get("_items") or script.get("affected" if kind == "versions" else "mitigations") or []
        col = R if kind == "versions" else G
        mark = "✗" if kind == "versions" else "✓"
        out.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="22" fill="#0a1522" stroke="{col}" stroke-width="4"/>'
                   f'<text x="{x0+40}" y="{y0+72}" font-family="{FONT}" font-weight="800" font-size="40" fill="{col}" '
                   f'letter-spacing="3">{escape(title)}</text>'
                   f'<rect x="{x0+40}" y="{y0+92}" width="{w-80}" height="3" fill="{col}" opacity="0.5"/>')
        y = y0 + 170
        for i, it in enumerate(items[:(n_aff if fixed else 4)]):
            rv = sc.get("_reveal") or []
            k = min(1.0, max(0.0, (age - (rv[i] if i < len(rv) else 0.2 + i * 0.3)) / 0.25))
            if k <= 0:
                break
            size = 46 if not fixed else 40
            while _text_w(it, size) > w - 170 and size > 30:
                size -= 2
            out.append(f'<g opacity="{k:.2f}"><text x="{x0+44}" y="{y}" font-family="{FONT}" font-weight="800" font-size="48" '
                       f'fill="{col}">{mark}</text><text x="{x0+110}" y="{y}" font-family="{FONT}" font-weight="700" '
                       f'font-size="{size}" fill="#ffffff">{escape(it)}</text></g>')
            y += 82 if not fixed else 62
        if fixed:
            k = min(1.0, max(0.0, (age - sc.get("_fix_reveal", dur * 0.6)) / 0.25))
            fy = y0 + 170 + 62 * len(items[:n_aff]) + 48  # fester Platz unter ALLEN Zeilen – schiebt nichts mehr
            bw = w - 60
            out.append(f'<g opacity="{k:.2f}"><rect x="{x0+30}" y="{fy-62}" width="{bw}" height="{fl_h*len(fixed)+50}" '
                       f'rx="16" fill="#06140c" stroke="{G}" stroke-width="3"/>'
                       f'<text x="{x0+56}" y="{fy-22}" font-family="{FONT}" font-weight="800" font-size="30" fill="{G}" '
                       f'letter-spacing="2">{FIX_LABEL[lang]}</text>')
            for j, fx in enumerate(fixed):
                size = 36 if many else 40
                while _text_w(fx, size) > bw - 110 and size > 26:
                    size -= 2
                out.append(f'<text x="{x0+56}" y="{fy+24+fl_h*j}" font-family="{FONT}" font-weight="800" font-size="{size}" '
                           f'fill="{G}">✓</text><text x="{x0+110}" y="{fy+24+fl_h*j}" font-family="{FONT}" '
                           f'font-weight="700" font-size="{size}" fill="#ffffff">{escape(fx)}</text>')
            out.append("</g>")
    out.append("</g>")
    return "".join(out)


def render(meta: dict, script: dict, lang: str, date: str, sources_line: str, out_path: Path,
           stills: list[float] | None = None):
    """Rendert das Video – oder mit stills nur Einzelbilder zu diesen Zeitpunkten (Storyboard, Sekunden statt Minuten)."""
    explain = script.get("format") == "explain"
    if explain:
        label, outro, src_label, end_kw = EXPLAIN_LABELS[lang]
        accent = CY
    else:
        label, outro, src_label = LABELS[lang]
        end_kw, accent = "Know the bite. Sleep tight.", G
    tail = 0.3 if script.get("loop") else 1.6  # Schleife: kein Ausklang, letztes Bild führt direkt in den Hook
    total = meta["duration"] + tail
    n = int(total * FPS)
    talk = _rms_track(meta["audio"], n) if not stills else np.zeros(n)
    chunks = _chunks(meta["words"])
    scenes = meta["scenes"]
    ampel = script.get("ampel", "gelb")
    cve, cvss = script.get("cve", "") or "", str(script.get("cvss", "") or "")
    defs = f'''<defs>{mascot.DEFS}
<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b1726"/><stop offset="1" stop-color="#132a42"/></linearGradient>
<radialGradient id="halo" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="{CY if explain else AMPEL_COL.get(ampel, G)}" stop-opacity="0.16"/><stop offset="1" stop-color="#0b1726" stop-opacity="0"/></radialGradient>
</defs>'''
    from . import broll, beats as beatmod
    for s_ in scenes:  # Beat-Agent: Bitey-Szenen in Takte mit eigener Überschrift/Bildausschnitt teilen
        if s_.get("visual", "mascot") == "mascot" and os.environ.get("BEATS", "1") == "1":
            s_["_beats"] = beatmod.plan(s_, meta["words"], lang)
    for s_ in scenes:  # Stock-Clips für markierte Szenen (Hook + max. 1 weitere) vorbereiten
        if s_.get("broll") and s_.get("visual", "mascot") == "mascot":
            s_["_broll"] = broll.frames(s_["broll"], s_["end"] - s_["start"], FPS, W, H, s_.get("broll_pick"))
    for s_ in scenes:
        if s_.get("visual") == "versions":
            s_["_reveal"] = reveal_times(s_, meta["words"], (script.get("affected") or [])[:4], sequential=False)
            fx = (script.get("fixed") or [])[:3]
            if fx:
                s_["_fix_reveal"] = min(reveal_times(s_, meta["words"], fx, sequential=False))
        elif s_.get("visual") == "mitigations":
            its = (script.get("mitigations") or [])[:4]
            rv = reveal_times(s_, meta["words"], its, sequential=False)
            order = sorted(range(len(its)), key=lambda i: rv[i])  # Liste in Sprechreihenfolge
            s_["_items"] = [its[i] for i in order]
            s_["_reveal"] = [rv[i] for i in order]
        elif s_.get("visual") == "flow":
            s_["_reveal"] = reveal_keys(s_, meta["words"], [_keys4(x) for x in s_.get("steps", [])], True)
        elif s_.get("visual") == "compare":
            s_["_reveal"] = reveal_keys(s_, meta["words"],
                                        [[_nrm(c.get("title", ""))] + _keys(c.get("subtitle", ""))
                                         for c in s_.get("columns", [])], True)
        elif s_.get("visual") == "list":
            s_["_reveal"] = reveal_keys(s_, meta["words"], [_keys4(x) for x in s_.get("items", [])], True)
        elif s_.get("visual") == "analogy":
            s_["_reveal"] = reveal_keys(s_, meta["words"], [_keys4(x or "x") for x in anal.label_keys(s_.get("analogy") or {})], False)
        elif s_.get("visual") == "doors":
            dd = s_.get("doors") or {}
            s_["_reveal"] = reveal_keys(s_, meta["words"], [_keys4(dd.get(k, "") or "x") for k in ("main", "back", "inside")], False)
    silent_video = out_path.with_suffix(".video.mp4")
    if stills:
        frame_ids = [min(n - 1, int(t * FPS)) for t in stills]
        still_paths = []
    else:
        frame_ids = range(n)
    ff = None if stills else subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", str(silent_video)], stdin=subprocess.PIPE)
    ci = 0
    for f in frame_ids:
        t = f / FPS
        if stills:
            ci = 0
        sc = next((s for s in scenes if s["start"] <= t < s["end"] + 0.18), scenes[-1] if t > scenes[-1]["start"] else scenes[0])
        while ci < len(chunks) - 1 and t >= chunks[ci + 1][0]["start"]:
            ci += 1
        chunk = chunks[ci] if chunks and chunks[ci][0]["start"] - 0.05 <= t <= chunks[ci][-1]["end"] + 0.25 else []
        blink = (t % 3.7) < 0.12
        bob = 12 * math.sin(2 * math.pi * t / 2.4)
        rot = 1.5 * math.sin(2 * math.pi * t / 3.1)
        in_tail = t > meta["duration"]
        expr = "relief" if in_tail else sc["expression"]
        disp = "shield" if in_tail else sc["display"]
        vis = "mascot" if in_tail else sc.get("visual", "mascot")
        si = scenes.index(sc) if sc in scenes else 0
        prev_vis = scenes[si - 1].get("visual", "mascot") if si > 0 else "mascot"
        next_vis = scenes[si + 1].get("visual", "mascot") if si + 1 < len(scenes) and not in_tail else "mascot"
        age_s, rest = t - sc["start"], sc["end"] - t
        if vis == "mascot":
            p = 0.0
        else:
            p = max(0.0, min(1.0, age_s / 0.45, (rest + 0.18) / 0.45))
            p = p * p * (3 - 2 * p)  # weiche S-Kurve statt Sprung
        # Maskottchen: zwischen zwei Grafik-Szenen bleibt es klein an seinem Platz (kein Hin- und Herspringen)
        pm = p
        if vis != "mascot" and ((prev_vis != "mascot" and age_s < 0.45) or (next_vis != "mascot" and rest < 0.45)):
            pm = 1.0
        tx, ty, ts = ((540, 1260, 0.62) if vis in ("doors", "analogy") else (540, 800, 0.55) if vis == "cta" else (540, 1215, 0.75) if vis == "compare"
                      else (985, 240, 0.26))  # klein oben rechts zwischen Datum und Überschrift-Kasten (beides frei, Redaktion 24.12.)
        mx, my, ms = 540 + (tx - 540) * pm, MASCOT_Y + (ty - MASCOT_Y) * pm, 1.72 - (1.72 - ts) * pm
        bts = sc.get("_beats") if vis == "mascot" and not in_tail else None
        bz, bx, by = beatmod.values(bts, age_s) if bts else (1.0, 0.0, 0.0)
        if bts:  # Takt: Bitey springt mit dem Bildausschnitt mit (leicht), Anzeige passt zur Aussage
            _, b_now, b_age = beatmod.current(bts, age_s)
            disp = b_now["display"] if b_now else disp
            mx += bx * 0.8
            ms *= 1 + (bz - 1) * 0.35
        # Abo-Szene (Redaktion 02.01.2027): Bitey stand winzig (0,40) direkt unter dem Abo-Knopf, die Antennen berührten
        # ihn fast (~15 px) → Bitey sitzt größer in der freien Mitte zwischen Like und Kommentar (unter dem @Handle).
        my = mascot_clear_y(my, ms, PUNCH_ZOOM if vis == "mascot" and not bts else 1.0, 12 * (1 - 0.5 * p),
                            SUB_GAP_WIDE if vis in ("mascot", "compare", "cta") else SUB_GAP)  # Untertitel nie über Bitey (Redaktion 24.12.)
        if vis in ("analogy", "doors") and not in_tail:
            # Redaktion 02.01.2027 (Tobias: „Problem mit dem überdeckten Bild lösen“): mascot_clear_y hob Bitey über den
            # Untertitel – mitten in die Beschriftungen der Analogie-Grafik. Bitey passt sich jetzt zwischen Grafik-
            # Unterkante (inkl. langsamem Zoom) und Untertitel ein, notfalls etwas kleiner.
            a_ = sc.get("analogy") or sc.get("doors") or {}
            a_ = a_ if vis == "analogy" else {**a_, "type": "doors"}
            pb = 960 + (anal.panel_bottom(a_) - 960) * (1 + DRIFT_ZOOM)
            my, ms = mascot_fit_below(my, ms, pb + ANALOGY_CLEAR, 1.0, 12)
        chip_on = bool(cve) and not in_tail and not explain and vis not in ("cta", "mitigations", "list", "compare")
        if chip_on and vis == "mascot":  # Antennen nie ins CVE-Schild (Redaktion 26.12.)
            # sichtbarer Abstand (36 px): bei 10 px wirkten die Antennenspitzen für die Bildprüfung wie „im Schild“
            my, ms = mascot_fit_below(my, ms, CHIP_Y + CHIP_H + CHIP_CLEAR, PUNCH_ZOOM if not bts else 1.0, 12)
        parts = [_background(t, ampel, CY if explain else None),
                 broll.layer(sc.get("_broll") or [], age_s, rest, FPS, W, H, first=1.0 if si == 0 else 0.0,
                             shade=(sc.get("broll_pick") or {}).get("shade", 0.22))
                 if sc.get("_broll") and not in_tail else "",
                 anal.motif_layer(script.get("bg_motif"), t) if not sc.get("_broll") else "",
                 _topbar(label, date, ampel, CY if explain else None)]
        if vis == "analogy" and p > 0:
            if (sc.get("analogy") or {}).get("type") == "doors":
                parts.append(_doors_panel({**sc, "doors": sc["analogy"]}, t - sc["start"], sc["end"] - sc["start"], p, accent))
            else:
                parts.append(anal.panel(sc, t - sc["start"], sc["end"] - sc["start"], p, accent, lang))
        elif vis == "doors" and p > 0:
            parts.append(_doors_panel(sc, t - sc["start"], sc["end"] - sc["start"], p, accent))
        elif vis == "cta" and p > 0:
            parts.append(_cta_panel(lang, t - sc["start"], sc["end"] - sc["start"], p, accent))
        elif vis in ("flow", "compare", "list") and p > 0:
            parts.append(_explain_panel(vis, sc, lang, t - sc["start"], p, accent))
        elif vis != "mascot" and p > 0:
            parts.append(_panel(vis, sc, script, lang, t - sc["start"], sc["end"] - sc["start"], p))
        if vis not in ("mascot", "cta") and p > 0 and not in_tail:
            # Grafik-Szenen nie als Standbild (Redaktion 26.12.: „Das Video hängt zwischendurch“ – 11 s dieselbe
            # Versionsgrafik): langsamer, gleichmäßiger Zoom von Hintergrund und Grafik (max. +3,5 %), Text bleibt ruhig lesbar
            dz = 1.0 + DRIFT_ZOOM * p * min(1.0, max(0.0, age_s) / max(4.0, sc["end"] - sc["start"]))  # p: beim Ausblenden weich zurück
            tfd = f'transform="translate(540 960) scale({dz:.4f}) translate(-540 -960)"'
            parts = [f'<g {tfd}>{"".join(parts[:3])}</g>', *parts[3:-1], f'<g {tfd}>{parts[-1]}</g>']
        parts.append(mascot.bug(mx, my + bob * (1 - 0.5 * p), ms, expression=expr, display=disp, cve=cve, cvss=cvss,
                                ampel=ampel, t=t, talk=float(talk[f]) if not in_tail else 0.0, blink=blink, rot=rot))
        # Dezenter Punch-in (Design-Studie: alle 2–3 s ein visueller Reiz) – nur Hintergrund/Clip und Bitey,
        # nie Texte, Grafiken, Kopfzeile oder Untertitel; in Grafik-Szenen und im Abspann gar nicht
        if bts:  # Beat-Schnitt: Hintergrund/Clip springt in den Ausschnitt des Takts (Bitey ist schon versetzt)
            tf = beatmod.transform(bz, bx, by)
            if tf:
                parts = [f'<g {tf}>{"".join(parts[:3])}</g>', *parts[3:]]
        elif vis == "mascot" and not in_tail:
            z = _punch(age_s)
            if z != 1.0:
                tf = f'transform="translate(540 960) scale({z:.4f}) translate(-540 -960)"'
                parts = [f'<g {tf}>{"".join(parts[:3])}</g>', *parts[3:-1], f'<g {tf}>{parts[-1]}</g>']
        if chip_on:
            parts.append(_cve_chip(cve, cvss, ampel))  # nicht über Aufruf/Tipps legen (Handle, Schilder)
        if in_tail:
            k = min(1.0, (t - meta["duration"]) / 0.3)
            parts.append(_keyword(end_kw, t - meta["duration"], False, accent))
            parts.append(f'<text x="540" y="1470" text-anchor="middle" font-family="{FONT}" font-weight="700" '
                         f'font-size="46" fill="#ffffff" opacity="{k:.2f}">{escape(outro)}</text>')
        else:
            # Szene 1: Überschrift ab dem ersten Bild voll sichtbar (entscheidet im Feed übers Weiterwischen)
            kw_age = t - sc["start"] + (1.0 if si == 0 else 0.0)
            kw_txt = sc.get("keyword", "")
            if bts:
                bk, b_now, b_age = beatmod.current(bts, age_s)
                if bk > 0 and b_now and not b_now.get("same"):
                    kw_txt, kw_age = b_now["kw"], b_age
                elif bk > 0 and b_now:
                    kw_txt = b_now["kw"]
            parts.append(_keyword(kw_txt, kw_age, sc["expression"] == "alarm", accent))
            parts.append(_subtitle(chunk, t, accent))
        if sources_line:
            parts.append(f'<text x="540" y="1640" text-anchor="middle" font-family="{FONT}" font-size="28" '
                         f'fill="#6f88a3">{escape(src_label)}: {escape(sources_line)}</text>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
               f'{defs}{"".join(parts)}</svg>')
        surf = PNGSurface(Tree(bytestring=svg.encode()), None, 96)
        if stills:
            sp = out_path.with_name(f"{out_path.stem}_{len(still_paths):02d}.png")
            surf.cairo.write_to_png(str(sp))
            still_paths.append(sp)
            continue
        ff.stdin.write(bytes(surf.cairo.get_data()))
    if stills:
        return still_paths
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("Video-Encoding fehlgeschlagen")
    # Übergangsgeräusche: bei Szenenwechseln, nie in den letzten 2 s (Rausch-Wächter/Ende bleiben sauber)
    # aus: Nutzer reagiert empfindlich auf jedes Rauschen – Whoosh-Geräusche nur mit SFX=1
    sfx_times = ([sc_["start"] for sc_ in scenes[1:] if sc_["start"] < meta["duration"] - 6.0]
                 if os.environ.get("SFX") == "1" else [])
    sfx = _sfx_track(sfx_times, total, out_path.with_suffix(".sfx.wav"))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent_video), "-i", meta["audio"], "-i", str(sfx),
                    "-filter_complex", f"[1:a]apad=pad_dur={tail}[v];[v][2:a]amix=inputs=2:duration=first:normalize=0[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
                    "-movflags", "+faststart", str(out_path)], check=True)
    sfx.unlink(missing_ok=True)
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


def storyboard(script: dict, lang: str, date: str, sources_line: str, out_jpg: Path) -> Path:
    """Storyboard ohne Stimme: geschätzte Zeiten (0,42 s/Wort), je Szene ein Bild am Szenenende, als Raster."""
    from . import tts
    t, scenes, words = 0.35, [], []
    for sc in script.get("scenes", []):
        d = max(1.5, len(sc.get("text", "").split()) * 0.42)
        scenes.append({**sc, "start": t, "end": t + d})
        words += tts._even_words(sc.get("text", ""), d, t)
        t += d + 0.15
    meta = {"audio": "", "duration": t, "scenes": scenes, "words": words}
    times = [max(s["start"] + 0.3, s["end"] - 0.3) for s in scenes][:12]
    shots = render(meta, script, lang, date, sources_line, out_jpg.with_suffix(".png"), stills=times)
    # Raster mit Pillow (ffmpeg-tile hat zuletzt nur 1–3 Bilder geliefert, 26.12.)
    from PIL import Image, ImageDraw, ImageFont
    cols = 4 if len(shots) > 6 else 3
    rows = -(-len(shots) // cols)
    tw, th, pad = 270, 480, 6
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + pad) + pad), (7, 17, 28))
    try:
        font = ImageFont.truetype(str(Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-Bold.otf"), 34)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    for i, sp in enumerate(shots):
        im = Image.open(sp).convert("RGB").resize((tw, th), Image.LANCZOS)
        x, y = pad + (i % cols) * (tw + pad), pad + (i // cols) * (th + pad)
        sheet.paste(im, (x, y))
        d = ImageDraw.Draw(sheet)
        d.rectangle([x + 8, y + th - 52, x + 52, y + th - 8], fill=(0, 0, 0))
        d.text((x + 18, y + th - 50), str(i + 1), font=font, fill=(255, 255, 255))
    sheet.save(out_jpg, quality=88)
    for sp in shots:
        sp.unlink(missing_ok=True)
    return out_jpg
