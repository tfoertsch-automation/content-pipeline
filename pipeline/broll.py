"""B-Roll: echte Stock-Clips als Hintergrund für Hook + 1 weitere Szene.
Quelle: Pixabay (PIXABAY_API_KEY) oder Pexels (PEXELS_API_KEY) – beide frei nutzbar, auch kommerziell, ohne Quellenangabe.
Ohne Schlüssel oder bei jedem Fehler: einfach der bisherige animierte Hintergrund (nie fatal)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from . import llm

CACHE = Path(tempfile.gettempdir()) / "bitey_broll"
MAX_SCENES = 3  # mehr Bildwechsel (Review 23.12.: zu wenig Abwechslung)


def plan(de: dict, en: dict, log=print) -> None:
    """Wählt Hook-Szene + höchstens eine weitere Bitey-Szene und schreibt eine englische Stock-Suche als "broll"."""
    if not (os.environ.get("PIXABAY_API_KEY") or os.environ.get("PEXELS_API_KEY")):
        return
    sc_de, sc_en = de.get("scenes") or [], en.get("scenes") or []
    cand = [i for i, s in enumerate(sc_en) if s.get("visual", "mascot") == "mascot" and i < len(sc_de)]
    if not cand:
        return
    lines = "\n".join(f"{i}: {sc_en[i].get('text', '')}" for i in cand)
    prompt = f"""Kurzes Security-Erklärvideo für Laien. Szenen, in denen nur das Maskottchen zu sehen ist:
{lines}
Wähle Szene {cand[0]} (Einstieg) und höchstens eine weitere, in der ein echtes Alltagsbild hilft – nicht die direkt
folgende Szene (nie zwei Clip-Szenen hintereinander) und nicht die letzte.
Gib je Szene eine englische Suche für Stock-Videos (2–4 Wörter, Alltagsszene, keine Marken, keine Logos, keine
Gesichter in Großaufnahme, nichts Gruseliges), z. B. "person using smartphone", "typing on laptop night",
"wifi router lights", "credit card online shopping". Wörtlich zeigen, was gesagt wird (Parkautomat, Brief, Handy),
keine abstrakten Begriffe ("security", "danger") – der Clip-Agent prüft danach Passung, Ruhe und Lesbarkeit und
verwirft alles, was nicht eindeutig passt. Lieber eine Szene weniger als ein beliebiger Clip.
JSON: {{"scenes": [{{"i": 0, "q": "..."}}]}}"""
    try:
        d, _ = llm.generate_json(prompt)
        picks = d.get("scenes") if isinstance(d, dict) else d
        n = 0
        for p in picks or []:
            i, q = int(p.get("i", -1)), str(p.get("q", "")).strip()[:60]
            if i in cand and q and n < MAX_SCENES:
                sc_de[i]["broll"] = q
                sc_en[i]["broll"] = q
                n += 1
        log(f"B-Roll: {n} Szene(n) " + ", ".join(f"{s['broll']!r}" for s in sc_de if s.get("broll")))
    except Exception as e:  # noqa: BLE001
        log(f"B-Roll-Plan übersprungen: {str(e)[:120]}")


def _cands_pixabay(q: str) -> list[str]:
    key = os.environ.get("PIXABAY_API_KEY", "")
    url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": key, "q": q, "safesearch": "true", "per_page": 12, "order": "popular"})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "bitey-pipeline"}), timeout=20) as r:
        hits = json.load(r).get("hits") or []
    out = []
    for h in hits:
        if (h.get("duration") or 0) < 5:
            continue
        v = h.get("videos") or {}
        for size in ("large", "medium"):
            f = v.get(size) or {}
            if f.get("url") and (f.get("height") or 0) >= 1080:
                out.append(f["url"])
                break
    return out


def _cands_pexels(q: str) -> list[str]:
    key = os.environ.get("PEXELS_API_KEY", "")
    url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": q, "orientation": "portrait", "size": "medium", "per_page": 8})
    req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": "bitey-pipeline"})
    with urllib.request.urlopen(req, timeout=20) as r:
        vids = json.load(r).get("videos") or []
    out = []
    for v in vids:
        if (v.get("duration") or 0) < 5:
            continue
        fs = [f for f in v.get("video_files") or [] if f.get("file_type") == "video/mp4"
              and (f.get("height") or 0) > (f.get("width") or 0) and 1000 <= (f.get("height") or 0) <= 2200]
        if fs:
            out.append(min(fs, key=lambda f: abs(f["height"] - 1920))["link"])
    return out


def candidates(q: str, n: int = 4) -> list[str]:
    out = []
    for fn, env in ((_cands_pixabay, "PIXABAY_API_KEY"), (_cands_pexels, "PEXELS_API_KEY")):
        if os.environ.get(env):
            try:
                out += fn(q)
            except Exception as e:  # noqa: BLE001
                print(f"B-Roll-Suche {q!r}: {str(e)[:100]}")
    return out[:n]


def _search_pixabay(q: str) -> str | None:
    """Pixabay hat fast nur Querformat – wir nehmen die höchste Auflösung und schneiden mittig auf Hochkant zu."""
    key = os.environ.get("PIXABAY_API_KEY", "")
    url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": key, "q": q, "safesearch": "true", "per_page": 10, "order": "popular"})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "bitey-pipeline"}), timeout=20) as r:
        hits = json.load(r).get("hits") or []
    for h in hits:
        if (h.get("duration") or 0) < 5:
            continue
        v = h.get("videos") or {}
        for size in ("large", "medium"):
            f = v.get(size) or {}
            if f.get("url") and (f.get("height") or 0) >= 1080:
                return f["url"]
    return None


def _search(q: str) -> str | None:
    if os.environ.get("PIXABAY_API_KEY"):
        try:
            link = _search_pixabay(q)
            if link or not os.environ.get("PEXELS_API_KEY"):
                return link
        except Exception as e:  # noqa: BLE001
            print(f"Pixabay {q!r}: {str(e)[:100]}")
            if not os.environ.get("PEXELS_API_KEY"):
                return None
    key = os.environ.get("PEXELS_API_KEY", "")
    url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": q, "orientation": "portrait", "size": "medium", "per_page": 8})
    req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": "bitey-pipeline"})
    with urllib.request.urlopen(req, timeout=20) as r:
        vids = json.load(r).get("videos") or []
    best = None
    for v in vids:
        if (v.get("duration") or 0) < 5:
            continue
        for f in v.get("video_files") or []:
            w, h = f.get("width") or 0, f.get("height") or 0
            if f.get("file_type") == "video/mp4" and h > w and 1000 <= h <= 2200:
                if not best or abs(h - 1920) < abs(best[1] - 1920):
                    best = (f["link"], h)
        if best:
            break
    return best[0] if best else None


def frames(q: str, seconds: float, fps: int, w: int, h: int, pick: dict | None = None) -> list[Path]:
    """Lädt (einmal je Suche) einen Hochkant-Clip und zerlegt ihn in abgedunkelte JPEG-Einzelbilder."""
    import fcntl
    try:
        pick = pick or {}
        d = CACHE / hashlib.sha1(f"{q}|{pick.get('url', '')}|{seconds:.1f}".encode()).hexdigest()[:16]
        CACHE.mkdir(parents=True, exist_ok=True)
        lock = open(CACHE / (d.name + ".lock"), "w")
        fcntl.flock(lock, fcntl.LOCK_EX)  # DE und EN rendern parallel – nur einer lädt, der andere wartet
        if not d.exists() or not any(d.glob("f*.jpg")):
            link = pick.get("url") or _search(q)
            if not link:
                return []
            d.mkdir(parents=True, exist_ok=True)
            src = d / "clip.mp4"
            req = urllib.request.Request(link, headers={"User-Agent": "bitey-pipeline"})
            with urllib.request.urlopen(req, timeout=60) as r:
                src.write_bytes(r.read())
            blur = f",gblur=sigma={pick['blur']}" if pick.get("blur") else ""
            slow = f"setpts={pick['slow']}*PTS," if pick.get("slow") else ""
            vf = (f"{slow}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},"
                  f"eq=brightness=-0.04:saturation=0.9{blur}")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-t", f"{seconds + 0.6:.2f}",
                            "-vf", vf, "-q:v", "5", str(d / "f%04d.jpg")], check=True)
        return sorted(d.glob("f*.jpg"))
    except Exception as e:  # noqa: BLE001
        print(f"B-Roll {q!r} übersprungen: {str(e)[:120]}")
        return []


def layer(fr: list[Path], age: float, rest: float, fps: int, w: int, h: int, first: float = 0.0,
          shade: float = 0.22) -> str:
    """SVG-Hintergrund aus dem passenden Einzelbild, sanft ein-/ausgeblendet, mit Abdunklung für Lesbarkeit."""
    if not fr:
        return ""
    img = fr[min(len(fr) - 1, max(0, int(age * fps)))]
    a = max(0.0, min(1.0, (age + first) / 0.35, (rest + 0.1) / 0.35))
    b64 = base64.b64encode(img.read_bytes()).decode()
    return (f'<g opacity="{a:.2f}"><image width="{w}" height="{h}" preserveAspectRatio="xMidYMid slice" '
            f'href="data:image/jpeg;base64,{b64}"/>'
            f'<rect width="{w}" height="{h}" fill="#07111d" opacity="{shade:.2f}"/></g>')
