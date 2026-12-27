"""Clip-Agent: prüft jeden vorgeschlagenen Stock-Clip, bevor er ins Video kommt.

1. Passung: Gemini sieht je Kandidat 3 Standbilder + den Satz der Szene und bewertet 0–10, ob der Clip genau das zeigt,
   worüber gesprochen wird (kein Rätselraten, keine Marken/Logos, keine Gesichter in Großaufnahme, nichts Verstörendes).
2. Ruhe: gemessene Bewegung zwischen den Bildern – hektische Clips fliegen raus oder laufen verlangsamt.
3. Lesbarkeit: Helligkeit und Unruhe genau dort, wo Überschrift (oben) und Untertitel (unten) stehen, bestimmen
   Abdunklung und Weichzeichner; danach Probebild mit Überschrift + Untertitel, das Gemini auf Lesbarkeit prüft.
4. Maß halten: höchstens 2 Clips je Video, nie in zwei Szenen hintereinander, nie in sehr kurzen Szenen; bei vielen
   Grafik-Szenen nur 1 Clip – Bitey und die Grafiken bleiben die Hauptsache.
Ergebnis je Szene in DE UND EN identisch ("broll_pick"), damit beide Sprachfassungen gleich aussehen."""
from __future__ import annotations

import io
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import llm

W, H = 540, 960          # Prüf-Auflösung (halbe Endgröße, gleicher Zuschnitt)
HEAD = (75, 165)         # Bereich der Überschrift (y, halbe Auflösung)
SUB = (690, 765)         # Bereich der Untertitel
MAX_MOTION = 30.0        # mittlere Bildänderung (0–255) – darüber zu hektisch
FIT_MIN = 7


def _grab(url: str, d: Path) -> list[np.ndarray]:
    """6 Bilder (0,5 s Abstand) im späteren Hochkant-Zuschnitt."""
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=2"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-t", "3.2", "-i", url, "-vf", vf, "-frames:v", "6",
                    str(d / "g%02d.png")], check=True, timeout=45)
    from PIL import Image
    return [np.asarray(Image.open(p).convert("RGB")) for p in sorted(d.glob("g*.png"))]


def _measure(frames: list[np.ndarray]) -> dict:
    gray = [f.mean(axis=2) for f in frames]
    motion = float(np.mean([np.abs(a - b).mean() for a, b in zip(gray, gray[1:])])) if len(gray) > 1 else 0.0
    zone = np.concatenate([g[HEAD[0]:HEAD[1]] for g in gray] + [g[SUB[0]:SUB[1]] for g in gray])
    return {"motion": round(motion, 1), "lum": round(float(zone.mean()), 1), "busy": round(float(zone.std()), 1)}


def _look(m: dict) -> dict:
    """Abdunklung/Weichzeichner aus Helligkeit und Unruhe der Textbereiche."""
    shade = 0.15 + (m["lum"] / 255) * 0.30 + min(m["busy"], 80) / 80 * 0.12
    return {"shade": round(min(0.5, max(0.15, shade)), 2), "blur": 2 if m["busy"] > 45 else 0,
            "slow": 1.3 if m["motion"] > MAX_MOTION * 0.7 else 0}


def _png(arr: np.ndarray) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.fromarray(arr).save(b, "PNG")
    return b.getvalue()


def _readable(frame: np.ndarray, look: dict, headline: str, sub: str) -> int:
    """Probebild wie im Video (Abdunklung, Überschrift-Kasten, Untertitel) – Gemini bewertet die Lesbarkeit 0–10."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    img = Image.fromarray(frame)
    if look.get("blur"):
        img = img.filter(ImageFilter.GaussianBlur(look["blur"] / 2))
    over = Image.new("RGBA", img.size, (7, 17, 29, int(255 * look["shade"])))
    img = Image.alpha_composite(img.convert("RGBA"), over)
    dr = ImageDraw.Draw(img)
    try:
        f1 = ImageFont.truetype(str(next(Path("assets/fonts").glob("*Bold*.otf"))), 34)
        f2 = ImageFont.truetype(str(next(Path("assets/fonts").glob("*Bold*.otf"))), 28)
    except Exception:  # noqa: BLE001
        f1 = f2 = ImageFont.load_default()
    for (y, text, font, box) in ((95, headline, f1, True), (715, sub, f2, True)):
        w = dr.textlength(text, font=font)
        if box:
            dr.rounded_rectangle([W / 2 - w / 2 - 18, y - 10, W / 2 + w / 2 + 18, y + 44], 12, fill=(14, 32, 52, 235))
        dr.text((W / 2 - w / 2, y), text, font=font, fill=(255, 255, 255))
    d, _ = llm.generate_json("Probebild eines Hochkant-Videos. Sind Überschrift oben und Untertitel unten auf dem "
                             "Handy sofort gut lesbar? Wirkt das Bild ruhig genug? JSON {\"lesbar\": 0-10, \"warum\": \"...\"}",
                             images=[_png(np.asarray(img.convert("RGB")))])
    return int(d.get("lesbar", 0) or 0)


def _limit(scenes: list[dict]) -> list[int]:
    """Welche markierten Szenen überhaupt einen Clip bekommen dürfen (Maß halten)."""
    panels = sum(1 for s in scenes if s.get("visual") not in (None, "mascot", "cta"))
    cap = 1 if panels >= 5 else 2
    picked: list[int] = []
    for i, s in enumerate(scenes):
        if not s.get("broll") or s.get("visual", "mascot") != "mascot" or len(s.get("text", "").split()) < 5:
            continue
        if picked and i - picked[-1] < 2:
            continue  # nie zwei Clip-Szenen direkt hintereinander
        picked.append(i)
        if len(picked) >= cap:
            break
    return picked


def check(de: dict, en: dict, title: str, log=print) -> list[dict]:
    """Bewertet und wählt Clips; schreibt broll_pick in DE und EN (oder entfernt den Clip). Nie fatal."""
    from . import broll
    sc_de, sc_en = de.get("scenes") or [], en.get("scenes") or []
    allowed = set(_limit(sc_de))
    report, used_urls = [], set()
    for i, s in enumerate(sc_de):
        if not s.get("broll"):
            continue
        q = s["broll"]
        pick = None
        try:
            from . import progress
            progress.step("Szenenbild, Marke, Überschriften & Rechtschreibung", detail=f"Clip-Agent prüft Szene {i + 1}: {q}")
        except Exception:  # noqa: BLE001
            pass
        if i in allowed:
            try:
                cands = []
                with tempfile.TemporaryDirectory() as tmp:
                    for n, url in enumerate(u for u in broll.candidates(q, 4) if u not in used_urls):
                        d = Path(tmp) / str(n)
                        d.mkdir()
                        try:
                            fr = _grab(url, d)
                        except Exception:  # noqa: BLE001
                            continue
                        if len(fr) < 3:
                            continue
                        m = _measure(fr)
                        if m["motion"] > MAX_MOTION * 1.6:
                            log(f"Clip-Agent: Szene {i + 1} Kandidat {n + 1} zu hektisch ({m['motion']})")
                            continue
                        cands.append({"url": url, "frames": [fr[0], fr[2], fr[-1]], "m": m})
                    if cands:
                        imgs = [_png(f) for c in cands for f in c["frames"]]
                        d, _ = llm.generate_json(
                            f"Video: \"{title}\" (kurzes Security-Erklärvideo für Laien, Maskottchen steht VOR dem Clip).\n"
                            f"Gesprochener Satz dieser Szene: \"{s.get('text', '')}\"\nÜberschrift: \"{s.get('keyword', '')}\"\n"
                            f"Du siehst {len(cands)} Clip-Kandidaten mit je 3 Bildern (Bilder 1–3 = Kandidat 1, 4–6 = Kandidat 2 …).\n"
                            "Bewerte je Kandidat: passt er GENAU zum Satz (versteht ein Laie sofort den Zusammenhang)? Abzug für "
                            "Marken/Logos, Gesichter in Großaufnahme, Text im Bild, Kitsch, Verstörendes, unpassende Stimmung.\n"
                            "Nur ECHTE Filmaufnahmen: Zeichentrick, flache Illustration, 3D-Animation oder Grafik → echt=false "
                            "(27.12.: Bildprüfung verwarf ein Video wegen eines illustrierten Clips).\n"
                            'JSON {"kandidaten": [{"nr": 1, "passung": 0-10, "ruhig": 0-10, "echt": true, "warum": "max. 12 Wörter"}]}',
                            images=imgs)
                        rated = {int(k.get("nr", 0)): k for k in (d.get("kandidaten") or []) if isinstance(k, dict)}
                        best = max(range(1, len(cands) + 1), key=lambda n: (rated.get(n, {}).get("passung", 0),
                                                                            rated.get(n, {}).get("ruhig", 0)))
                        r = rated.get(best, {})
                        if (int(r.get("passung", 0) or 0) >= FIT_MIN and int(r.get("ruhig", 0) or 0) >= 5
                                and r.get("echt", True) is not False):
                            c = cands[best - 1]
                            look = _look(c["m"])
                            sub = " ".join(s.get("text", "").split()[:4])
                            score = _readable(c["frames"][1], look, s.get("keyword", ""), sub)
                            if score < 8:  # nachschärfen und einmal neu prüfen
                                look = {**look, "shade": min(0.55, look["shade"] + 0.12), "blur": max(look["blur"], 3)}
                                score = _readable(c["frames"][1], look, s.get("keyword", ""), sub)
                            if score >= 7:
                                pick = {"url": c["url"], **look, "fit": int(r.get("passung", 0)), "readable": score,
                                        "why": str(r.get("warum", ""))[:80], "motion": c["m"]["motion"]}
            except Exception as e:  # noqa: BLE001
                log(f"Clip-Agent: Szene {i + 1}: {llm.redact(str(e))[:120]}")
        if pick:
            used_urls.add(pick["url"])  # nie denselben Clip zweimal im Video (Review 23.12.)
        for sc in (s, sc_en[i] if i < len(sc_en) else {}):
            if pick:
                sc["broll_pick"] = pick
            else:
                sc.pop("broll", None)
                sc.pop("broll_pick", None)
        report.append({"scene": i + 1, "query": q, "ok": bool(pick),
                       **({k: pick[k] for k in ("fit", "readable", "why")} if pick else {})})
        log(f"Clip-Agent: Szene {i + 1} {q!r} → " + (f"übernommen (Passung {pick['fit']}/10, lesbar {pick['readable']}/10)"
                                                     if pick else "nicht erlaubt (Maß: max. Clips/nie direkt hintereinander) – bleibt animiert"
                                                     if i not in allowed else "kein passender, ruhiger Clip – bleibt animiert"))
    de["clip_report"] = report
    en["clip_report"] = report
    return report
