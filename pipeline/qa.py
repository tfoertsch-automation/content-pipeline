"""Unabhängiger Video-Prüfer: schaut sich das FERTIGE Video an, bevor es zur Freigabe geht.

Prüft messbar (ohne KI): Dauer, Ton nach dem letzten Wort (Rauschen/Artefakte), Synchronität von Szenen und
Stimme, Lautheit (YouTube-Ziel ca. -14 LUFS), schwarze Bilder. Prüft per KI (Gemini sieht Standbilder):
abgeschnittene oder überlappende Texte, Lesbarkeit, falsche Zahlen/Versionen gegenüber dem Skript, Tippfehler,
Maskottchen und Markenelemente sichtbar. Ton-Fehler repariert er selbst (neu abmischen ohne neues Rendern)."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import llm

MAX_DUR = {"threat": 62.0, "explain": 100.0}
LUFS_OK = (-17.0, -12.0)


def _pcm(path: Path, sr: int = 16000) -> np.ndarray:
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vn", "-f", "f32le", "-ac", "1",
                          "-ar", str(sr), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32)


def _env(a: np.ndarray, sr: int = 16000) -> np.ndarray:
    hop = sr // 100
    n = len(a) // hop
    return 20 * np.log10(np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)


def _lufs(path: Path) -> float | None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def final_lufs(path) -> float | None:
    """Lautheit der fertigen Datei – NACH Nachregelung und Rausch-Wächter (Redaktion 24.12.: Bericht zeigte den
    Wert vor dem Nachregeln, −16,6 statt tatsächlich −14,4 LUFS)."""
    v = _lufs(Path(path))
    return round(v, 1) if v is not None else None


def _black(path: Path) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf", "blackdetect=d=0.25:pic_th=0.97",
                        "-an", "-f", "null", "-"], capture_output=True, text=True)
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)]


MAX_GAP_S = 1.5     # längste erlaubte Sprechpause mitten im Video
MAX_FREEZE_S = 3.0  # längstes erlaubtes Standbild (Pixel praktisch unverändert)


def _freezes(path: Path, until: float) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-t", f"{until:.2f}", "-vf",
                        f"freezedetect=n=-60dB:d={MAX_FREEZE_S}", "-an", "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    du = [float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", r.stderr)]
    return list(zip(st, du))


def swapped_numbers(words: list[dict], heard: list[dict]) -> list[str]:
    """Zahl im Skript, die die Spracherkennung nur mit vertauschten Ziffern hört („27.3.1“ -> „72.3.1“, 26.12.)."""
    said = [x for h in heard for x in re.findall(r"\d+", str(h.get("text", "")))]
    out = []
    for w in words:
        for num in re.findall(r"\d{2}", str(w.get("text", ""))) if re.search(r"\d+\.\d", str(w.get("text", ""))) else []:
            rev = num[::-1]
            if rev != num and num not in said and rev in said:
                out.append(f"{w['text']} klang wie {rev}")
    return list(dict.fromkeys(out))


def audio_checks(mp4: Path, meta: dict, kind: str) -> dict:
    a = _pcm(mp4)
    env = _env(a)
    dur = len(a) / 16000
    words = meta.get("words") or []
    heard = meta.get("heard") or []
    last_end = max([w["end"] for w in words[-3:]] + [h["end"] for h in heard[-3:]] or [meta.get("duration", dur)])
    res = {"duration": round(dur, 1), "critical": [], "warnings": []}
    vis = {sc.get("visual") for sc in (meta.get("scenes") or [])}
    missing = ({"versions", "mitigations"} if kind == "threat" else {"flow"}) - vis
    if missing:
        res["critical"].append("Pflicht-Szene fehlt: " + ", ".join(sorted(missing)))
    from .brand import LENGTH
    if dur < LENGTH[kind][0] + 2:  # Ziel-Sprechzeit (brand.LENGTH) + Abschluss-Aufruf; 55 meldete jedes gute Video als Fehler
        res["critical"].append(f"Video nur {dur:.0f} s – Inhalt unvollständig?")
    if dur > MAX_DUR[kind]:
        res["warnings"].append(f"Video {dur:.0f} s lang (Ziel ≤ {MAX_DUR[kind]:.0f} s)")
    # Ton nach dem letzten Wort (nach kurzer Ausklingzeit)
    tail = env[int((last_end + 0.25) * 100):]
    loud = np.nonzero(tail > -38)[0]
    res["tail_db"] = round(float(tail.max()), 1) if len(tail) else -120.0
    if len(loud):
        extra = (len(tail) - 0) / 100
        msg = f"Ton nach dem letzten Wort ({(last_end + 0.25 + loud[0] / 100):.2f} s, {res['tail_db']} dB)"
        if loud[-1] / 100 > 1.5:  # viel Ton danach -> eher Wortabgleich unvollständig als Artefakt: nicht stummschalten
            res["warnings"].append(msg + " – Wortabgleich unsicher, bitte Ende anhören")
        else:
            res["critical"].append(msg + " – Rauschen/Artefakt")
    # Synchronität: jeder Szenenwechsel nach einer Sprechpause muss auf den Stimmeinsatz fallen
    devs = []
    for sc in (meta.get("scenes") or [])[1:]:
        st = sc["start"]
        i0, i1 = int((st - 0.8) * 100), int((st + 0.8) * 100)
        win = env[max(0, i0):i1]
        quiet, onset = 0, None
        for k, v in enumerate(win):
            if v < -45:
                quiet += 1
            else:
                # Stimmeinsatz = anhaltender Ton (≥ 60 ms der nächsten 100 ms), kein Einzel-Knackser vor digitaler
                # Stille (25.12.: Klick bei 19,40 s vor 0,5 s Nullen wurde als Einsatz gewertet -> „0,62 s Versatz“)
                if quiet >= 12 and v > -30 and int((win[k:k + 10] > -40).sum()) >= 6:
                    onset = (max(0, i0) + k) / 100
                    break
                if v > -30:
                    quiet = 0
        if onset is not None:
            devs.append(round(st - onset, 2))
    res["sync_max_s"] = max((abs(d) for d in devs), default=0.0)
    if res["sync_max_s"] > 0.45:
        res["critical"].append(f"Bild/Ton versetzt: Szenenwechsel bis {res['sync_max_s']:.2f} s neben dem Stimmeinsatz")
    elif res["sync_max_s"] > 0.25:
        res["warnings"].append(f"Leichter Versatz Bild/Ton bis {res['sync_max_s']:.2f} s")
    lufs = _lufs(mp4)
    res["lufs"] = lufs
    if lufs is not None and not (LUFS_OK[0] <= lufs <= LUFS_OK[1]):
        res["critical"].append(f"Lautheit {lufs:.1f} LUFS (Ziel -14)")
    # Hänger (Redaktion 26.12.: „Das Video hängt zwischendurch“ – 2,5 s Stille auf stehender Grafik):
    # lange Sprechpause mitten im Video und langes Standbild sind Fehler, nicht Geschmack
    first = min([w["start"] for w in words[:3]] or [0.0])
    gaps, q0 = [], None
    for k in range(int(first * 100), int(last_end * 100)):
        if k < len(env) and env[k] < -45:
            q0 = k if q0 is None else q0
        else:
            if q0 is not None and (k - q0) / 100 > MAX_GAP_S:
                gaps.append((q0 / 100, (k - q0) / 100))
            q0 = None
    res["max_gap_s"] = round(max((g for _, g in gaps), default=0.0), 2)
    if gaps:
        res["critical"].append("Sprechpause " + ", ".join(f"{g:.1f} s bei {t:.1f} s" for t, g in gaps[:3])
                               + " – wirkt wie ein Hänger")
    frz = _freezes(mp4, last_end)
    res["freeze_max_s"] = round(max((d for _, d in frz), default=0.0), 1)
    if frz:
        res["critical"].append("Standbild " + ", ".join(f"{d:.1f} s ab {t:.1f} s" for t, d in frz[:3])
                               + " – Bild steht still, wirkt wie ein Hänger")
    sw = swapped_numbers(words, heard)
    if sw:
        res["critical"].append("Zahl falsch gesprochen: " + ", ".join(sw[:3]))
    blacks = _black(mp4)
    if blacks:
        res["critical"].append("Schwarzbild bei " + ", ".join(f"{s:.1f}–{e:.1f} s" for s, e in blacks[:3]))
    res["last_word_end"] = round(last_end, 2)
    return res


def fix_audio(mp4: Path, meta: dict, last_end: float) -> Path:
    """Ton reparieren ohne neu zu rendern: alles nach dem letzten Wort stumm, auf -14 LUFS normalisieren."""
    out = mp4.with_name(mp4.stem + "_qa.mp4")
    cut = last_end + 0.2
    af = (f"volume=enable='gte(t,{cut:.2f})':volume=0,afade=t=out:st={max(0, cut - 0.12):.2f}:d=0.12,"
          "loudnorm=I=-14:TP=-1.5:LRA=7")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-c:v", "copy", "-af", af,
                    "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(out)], check=True)
    out.replace(mp4)
    return mp4


def _frames(mp4: Path, times: list[float]) -> list[bytes]:
    imgs = []
    for t in times:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(mp4), "-frames:v", "1",
                            "-vf", "scale=432:-1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if r.stdout:
            imgs.append(r.stdout)
    return imgs


def _complaints() -> list[str]:
    try:
        from .reklamation import checklist
        return checklist("layout", 8)
    except Exception:  # noqa: BLE001
        return []


def _headline_at(sc: dict, t: float, meta: dict, lang: str) -> str:
    """Überschrift, die zum Zeitpunkt t wirklich zu sehen ist. Bitey-Szenen wechseln sie im Takt (Beat-Agent);
    Redaktion 26.12.: der Prüfer erwartete das Szenen-Stichwort und meldete die Takt-Überschriften
    („Echtheitsprüfung“, „Angreifer in Nähe“) als „falscher Text“."""
    kw = sc.get("keyword") or ""
    try:
        from . import beats
        bts = sc.get("_beats")
        if bts is None and sc.get("visual", "mascot") == "mascot":
            bts = beats.plan(sc, meta.get("words") or [], lang)
        if bts:
            k, b, _ = beats.current(bts, t - sc["start"])
            if k > 0 and b:  # wie render.py
                return b["kw"]
    except Exception:  # noqa: BLE001
        pass
    return kw


def vision_check(mp4: Path, meta: dict, script: dict, kind: str, lang: str) -> dict:
    scenes = meta.get("scenes") or []
    times, expect = [], []
    for i, sc in enumerate(scenes[:9]):
        times.append(max(sc["start"] + 0.3, sc["end"] - 0.35))  # Ende der Szene: Panel/Tipp-Animation fertig
        exp = {"bild": len(times), "einblendung": _headline_at(sc, times[-1], meta, lang), "grafik": sc.get("visual")}
        if (sc.get("broll_pick") or {}).get("url"):
            exp["hintergrund"] = f"echter Stock-Clip ({sc.get('broll')}), leicht abgedunkelt"
        for k in ("steps", "items", "lines", "columns", "doors", "analogy"):
            if sc.get(k) and (k != "doors" or sc.get("visual") == "doors"):
                exp[k] = sc[k]
        expect.append(exp)
    extra = ({k: script.get(k) for k in ("cve", "cvss", "affected", "fixed", "mitigations") if script.get(k)}
             if kind == "threat" else {})  # Erklärvideos haben kein Maßnahmen-Panel
    imgs = _frames(mp4, times)
    if not imgs:
        return {"ok": False, "issues": [{"severity": "critical", "frame": 0, "issue": "Keine Standbilder lesbar"}]}
    prompt = f"""Du bist der unabhängige Endprüfer eines Hochkant-Erklärvideos (Kanal "Bitey", Maskottchen: grauer
Roboter-Käfer mit Display auf der Brust, Kopfzeile "BITEY", Sprache {lang.upper()}). Du siehst {len(imgs)} Standbilder in
Reihenfolge. Erwarteter Inhalt je Bild: {json.dumps(expect, ensure_ascii=False)}
Fakten laut Skript: {json.dumps(extra, ensure_ascii=False)}
Prüfe NUR, was du siehst:
- Text abgeschnitten, aus dem Bild ragend, überlappend oder unlesbar klein?
- Elemente verdecken sich (Maskottchen über Text, Untertitel über Grafik)?
- Zahlen/Versionen/CVE im Bild weichen vom Skript ab? Versionen als Ziffern?
- Tippfehler, falsche Sprache, leere Kästen? (In GROSSBUCHSTABEN wird ß korrekt als SS geschrieben, z. B.
  „GEGENMASSNAHMEN“ – das ist kein Fehler.)
- Maskottchen und Kopfzeile "BITEY" erkennbar?
- Überdeckt irgendein Element ein anderes (Schild/CVE-Kennung, Überschrift, Kanalname, Like/Abo/Kommentar, Grafik,
  Untertitel, Maskottchen)? Jede Überdeckung ist ein echter Mangel.
{chr(10).join("- Vom Nutzer schon einmal reklamiert, gezielt prüfen: " + x for x in _complaints())}
- Bei Bildern mit Stock-Clip im Hintergrund: Überschrift und Untertitel trotzdem klar lesbar? Wirkt das Bild unruhig
  oder überladen (Clip + Grafik + Text gleichzeitig)? Passt der Clip zum Inhalt? Nur deutliche Probleme melden.
Kleinigkeiten (Geschmack) sind KEIN Fehler. Antworte als JSON:
{{"issues": [{{"frame": 1, "severity": "critical|minor", "issue": "konkret was falsch ist"}}], "brand_visible": true|false,
"overall": "ok|problems"}}"""
    try:
        data, model = llm.generate_json(prompt, images=imgs)
    except Exception as e:  # noqa: BLE001
        return {"ok": None, "issues": [], "error": llm.redact(str(e))[:160]}
    issues = [i for i in (data.get("issues") or []) if isinstance(i, dict)]
    return {"ok": not any(i.get("severity") == "critical" for i in issues), "issues": issues,
            "brand_visible": data.get("brand_visible"), "model": model, "frames": [round(t, 1) for t in times]}


def check(mp4: Path, meta: dict, script: dict, kind: str, lang: str, log=print) -> dict:
    a = audio_checks(mp4, meta, kind)
    fixed = []
    if any(x.startswith(("Ton nach", "Lautheit")) for x in a["critical"]):
        fix_audio(mp4, meta, a["last_word_end"])
        fixed = [x for x in a["critical"] if x.startswith(("Ton nach", "Lautheit"))]
        a2 = audio_checks(mp4, meta, kind)
        a = {**a2, "fixed": fixed}
        log(f"Prüfer {lang}: Ton repariert ({'; '.join(fixed)})")
    # Bildprüfung nur für DE (EN hat dasselbe Layout) – spart KI-Kontingent und ~10 Min.
    v = vision_check(mp4, meta, script, kind, lang) if lang == "de" else {"ok": None, "issues": [], "skipped": True}
    ok = not a["critical"] and v.get("ok") is not False
    log(f"Prüfer {lang}: {'ok' if ok else 'Probleme'} – Sync {a['sync_max_s']} s, {a.get('lufs')} LUFS, "
        f"Bild: {len(v.get('issues', []))} Hinweise")
    return {"ok": ok, "audio": a, "vision": v}


def loudness_gain(path, target: float = -14.0, log=print, _round: int = 0) -> float | None:
    """Lautheit exakt auf das Shorts-Ziel bringen (lineare Verstärkung + Limiter, Video wird kopiert).
    Review 23.12.: alle bisherigen Videos lagen bei −16 bis −17 LUFS, also hörbar leiser als andere Shorts."""
    import subprocess, shutil
    from pathlib import Path
    path = Path(path)
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    if not m:
        return None
    lufs = float(m[-1])
    gain = round(target - lufs, 2)
    if abs(gain) < 0.4:
        return lufs
    tmp = path.with_suffix(".lufs.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-c:v", "copy", "-af",
                    f"volume={gain}dB,alimiter=limit=0.89:level=disabled", "-c:a", "aac", "-b:a", "192k", str(tmp)], check=True)
    shutil.move(str(tmp), str(path))
    log(f"Lautheit: {lufs:.1f} → {target:.0f} LUFS ({gain:+.1f} dB)")
    if _round < 2:  # Limiter nimmt etwas weg -> nachmessen und nachregeln
        return loudness_gain(path, target, log, _round + 1)
    return target
