"""Rausch-Wächter: garantiert ein sauberes Ende ohne Rauschen/Zischen/Atmer nach dem letzten Wort.

Die KI-Stimme hängt gelegentlich nach dem letzten Wort ein kurzes Rauschen an (oft nach einer winzigen Pause,
laut, breitbandig um 4–5 kHz). Der Wächter findet den letzten STIMMHAFTEN Laut (Tonhöhe per Autokorrelation),
erlaubt danach nur einen kurzen, direkt anschließenden Endkonsonanten (z. B. das „s“ in „comments“) und schneidet
alles Weitere weg. Er läuft auf der Stimmspur UND noch einmal auf dem fertigen Video und prüft das Ergebnis nach."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 16000
HOP = SR // 100          # 10 ms
WIN = int(SR * 0.03)     # 30 ms


def _pcm(path: Path) -> np.ndarray:
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vn", "-f", "f32le", "-ac", "1",
                          "-ar", str(SR), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32)


def _frames(a: np.ndarray):
    n = max(0, (len(a) - WIN) // HOP)
    db = np.empty(n)
    voiced = np.zeros(n, dtype=bool)
    lo, hi = SR // 300, SR // 70  # Tonhöhe 70–300 Hz
    freqs = np.fft.rfftfreq(WIN, 1 / SR)
    hann = np.hanning(WIN)
    for k in range(n):
        seg = a[k * HOP:k * HOP + WIN]
        e = float(np.mean(seg * seg))
        db[k] = 10 * np.log10(e + 1e-12)
        if db[k] > -38:
            s = seg - seg.mean()
            ac = np.correlate(s, s, "full")[WIN - 1:]
            pitch = float(ac[lo:hi].max() / ac[0]) if ac[0] > 0 else 0.0
            sp = np.abs(np.fft.rfft(s * hann)) + 1e-9
            flat = float(np.exp(np.mean(np.log(sp))) / np.mean(sp))
            cen = float((sp * freqs).sum() / sp.sum())
            voiced[k] = db[k] > -32 and (pitch > 0.35 or (flat < 0.3 and cen < 2500))  # Vokal/stimmhafter Laut
    return db, voiced


# Letzter Laut des festen Schluss-Satzes je Format/Sprache (siehe brand.CTA): bestimmt, wie viel nach dem
# letzten stimmhaften Laut noch erlaubt ist. vowel = nichts; fricative = durchgehendes s/ch; plosive = kurze
# Verschlusspause + kurzer Lösungslaut (t/k/p).
END_CLASS = {("threat", "de"): "vowel",      # „… unter dem Video.“
             ("threat", "en"): "fricative",  # „… in the comments.“
             ("explain", "de"): "plosive",   # „… sehen möchtet.“
             ("explain", "en"): "plosive"}
# Modus „Schluss-Frage“ (state/cta.json): andere letzte Wörter
END_CLASS_FRAGE = {("threat", "de"): "plosive",   # „… nächsten Bug.“
                   ("threat", "en"): "plosive",   # „… next bug.“
                   ("explain", "de"): "vowel",    # „… nächste Thema.“
                   ("explain", "en"): "plosive"}  # „… next topic.“


def end_class(kind: str, lang: str, scene_text: str) -> str | None:
    from .brand import CTA
    if scene_text.strip() == CTA.get((kind, lang), "").strip():
        return END_CLASS.get((kind, lang))
    return END_CLASS_FRAGE.get((kind, lang))
   # „… want to see next.“


def find_cut(a: np.ndarray, end_class: str | None = None) -> float | None:
    """Zeitpunkt (s), ab dem nur noch Artefakt kommt – oder None, wenn das Ende sauber ist."""
    if end_class:
        db, voiced = _frames(a)
        run_end = [k for k in range(2, len(voiced)) if voiced[k] and voiced[k - 1] and voiced[k - 2]]
        if not run_end:
            return None
        lv = run_end[-1]
        if end_class == "vowel":
            end = lv + 6                      # 60 ms Ausklang
        elif end_class == "fricative":
            end = lv + 1                      # durchgehender Zischlaut bis zur ersten Pause, max. 220 ms
            while end < len(db) and end - lv <= 22 and db[end] > -42:
                end += 1
        else:                                 # plosive: Ausklang, Verschlusspause (max. 80 ms), Lösungslaut (max. 120 ms)
            end = lv + 1
            while end < len(db) and end - lv <= 5 and db[end] > -30:
                end += 1
            p0 = end
            while end < len(db) and end - p0 < 8 and db[end] <= -30:
                end += 1
            b0 = end
            while end < len(db) and end - b0 < 12 and db[end] > -38:
                end += 1
        rest = db[end + 4:]
        if not len(rest) or rest.max() <= -42:
            return None
        return end * HOP / SR
    db, voiced = _frames(a)
    if not voiced.any():
        return None
    # letzter stimmhafter Laut = Ende eines Laufs von mind. 3 stimmhaften Frames (30 ms) – Einzelausreißer zählen nicht
    run_end = [k for k in range(2, len(voiced)) if voiced[k] and voiced[k - 1] and voiced[k - 2]]
    if not run_end:
        return None
    last_v = run_end[-1]
    # nach dem letzten stimmhaften Laut: max. 200 ms Endkonsonant (z. B. „t“, „s“), aber nur OHNE Pause davor –
    # ein Geräusch nach einer kurzen Lücke ist das typische Rausch-Artefakt der KI-Stimme
    k, end, quiet = last_v + 1, last_v + 1, 0
    while k < len(db) and k - last_v <= 20:
        quiet = quiet + 1 if db[k] < -30 else 0
        if quiet >= 2 or db[k] < -38:
            break
        end = k + 1
        k += 1
    rest = db[end + 6:]  # Ausblendbereich direkt am Schnitt nicht mitzählen
    if not len(rest) or rest.max() <= -45:
        return None  # danach nur noch Stille: sauber
    return end * HOP / SR + 0.02


def clean(path: Path, video: bool = False, end_class: str | None = None, not_before: float = 0.0) -> dict:
    """Schneidet ein Rauschen am Ende stumm (mit 40 ms Ausblendung) und prüft das Ergebnis nach.
    not_before: Ende des letzten gesprochenen Worts laut Zeitplan – davor wird nie geschnitten (schützt leise
    Wortenden wie „denn“ am Schleifen-Ende)."""
    a = _pcm(path)
    cut = find_cut(a, end_class)
    if cut is not None and not_before and cut < not_before + 0.06:
        cut = not_before + 0.06 if len(a) / SR > not_before + 0.12 else None
    res = {"cut_at": None, "ok": True}
    if cut is None:
        return res
    tail_db = float(10 * np.log10(np.mean(a[int(cut * SR):] ** 2) + 1e-12))
    out = path.with_name(path.stem + "_clean" + path.suffix)
    af = f"afade=t=out:st={max(0.0, cut - 0.04):.3f}:d=0.04,volume=enable='gte(t,{cut:.3f})':volume=0"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path)]
    cmd += (["-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart"]
            if video else ["-af", af])
    subprocess.run(cmd + [str(out)], check=True)
    out.replace(path)
    after = _pcm(path)
    rest = after[int((cut + 0.05) * SR):]
    res.update(cut_at=round(cut, 2), removed_db=round(tail_db, 1),
               ok=not len(rest) or float(np.abs(rest).max()) < 10 ** (-50 / 20))
    return res


def voice_end(path: Path) -> float | None:
    """Echtes Sprechende: Ende des letzten STIMMHAFTEN Lauts (Tonhöhe) plus höchstens 60 ms direkt anschließender
    Endkonsonant ohne Pause. Alles danach – Hauch, Zischen, Rauschen, abgesetzte Geräusche – zählt nie als Sprache.
    (Der Zeitplan der Spracherkennung schließt solche Geräusche oft ins letzte Wort ein und taugt dafür nicht.)"""
    a = _pcm(path)
    db, voiced = _frames(a)
    run = [k for k in range(2, len(voiced)) if voiced[k] and voiced[k - 1] and voiced[k - 2]]
    if not run:
        return None
    k = run[-1]
    extra = 0
    while k + 1 < len(db) and db[k + 1] > -40 and extra < 6:  # max. 60 ms Endkonsonant, ohne Lücke
        k += 1
        extra += 1
    return round((k * HOP + WIN) / SR, 3)


def audio_end(path: Path, near: float) -> float:
    """Kompatibilität: Sprechende aus dem Ton (nicht aus dem Zeitplan)."""
    v = voice_end(path)
    return v if v is not None else near


def soften_tail(path: Path, word_end: float, video: bool = True) -> float:
    """Schleifen-Ende: erst wenn die Stimme wirklich zu Ende ist (gemessen, nicht nur Zeitplan), die letzten ~0,12 s
    weich ausblenden und danach stumm – das Wort bleibt ganz hörbar, der Hauch/das Zischen danach verschwindet.
    Gibt das verwendete Wortende zurück."""
    we = voice_end(path) or word_end  # gemessenes Sprechende – Geräusche danach werden immer entfernt
    st = max(0.0, we - 0.08)
    af = (f"afade=t=out:st={st:.3f}:d=0.10,lowpass=f=6000:enable='gte(t,{st:.3f})',"
          f"volume=enable='gte(t,{we + 0.02:.3f})':volume=0")
    out = path.with_name(path.stem + "_soft" + path.suffix)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path)]
    cmd += (["-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart"]
            if video else ["-af", af])
    subprocess.run(cmd + [str(out)], check=True)
    out.replace(path)
    return we


def end_report(path: Path) -> dict:
    """Abnahme des Endes: abruptes Abreißen (Klick/„Kleckern“) und einzeln abgesetztes letztes Wort erkennen."""
    a = _pcm(path)
    hop = int(0.02 * SR)
    lv = [20 * np.log10(np.sqrt(np.mean(a[i:i + hop] ** 2)) + 1e-12) for i in range(0, len(a) - hop, hop)]
    voiced = [i for i, v in enumerate(lv) if v > -40]
    if not voiced:
        return {"abrupt": False, "isolated": False}
    last = voiced[-1]
    nxt = lv[last + 1] if last + 1 < len(lv) else -120
    # von Sprachpegel direkt in Stille – aber nur, wenn der Pegel davor NICHT abklingt. 27.12.: soften_tail blendet
    # 0,1 s linear aus; der letzte 20-ms-Block lag dabei noch bei −30 dB und galt als „Abriss“, das Qualitäts-Tor
    # hielt ein sauberes Video zurück. Ausgeblendet = mind. 6 dB unter den 100 ms davor.
    prev = lv[max(0, last - 6):max(0, last - 1)]
    ref = 10 * np.log10(np.mean([10 ** (v / 10) for v in prev]) + 1e-12) if prev else lv[last]
    abrupt = lv[last] > -36 and nxt < -70 and (ref - lv[last]) < 6
    # einzelnes kurzes Wort nach langer Pause (z. B. „… Version, — denn.“)
    run_start = last
    while run_start > 0 and lv[run_start - 1] > -40:
        run_start -= 1
    gap = 0
    j = run_start - 1
    while j > 0 and lv[j] <= -40:
        gap += 1
        j -= 1
    isolated = (last - run_start + 1) * 0.02 < 0.4 and gap * 0.02 > 0.35
    return {"abrupt": bool(abrupt), "isolated": bool(isolated), "end": round((last + 1) * 0.02, 2)}
