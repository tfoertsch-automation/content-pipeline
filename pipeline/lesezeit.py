"""Lesezeit-Agent: Grafiken mit viel Text (Vergleich, Liste, Ablauf, Tipps, Versionen) bleiben lange genug stehen.
Ist eine solche Szene kürzer als die Lesezeit ihrer Einblendungen, wird am Szenenende eine kurze Sprechpause
eingefügt (max. 2 s) – Stimme, Untertitel und Szenen verschieben sich entsprechend. So muss niemand pausieren."""
from __future__ import annotations

import subprocess
from pathlib import Path

PANELS = ("compare", "list", "flow", "mitigations", "versions", "analogy")
BASE, PER_WORD, MAX_PAD = 2.0, 0.4, 2.5


def _panel_words(sc: dict) -> int:
    n = len(str(sc.get("list_title", "")).split())
    for k in ("items", "steps", "mitigations"):
        n += sum(len(str(x).split()) for x in sc.get(k) or [])
    for c in sc.get("columns") or []:
        if isinstance(c, dict):
            n += len(str(c.get("title", "")).split()) + len(str(c.get("subtitle", "")).split())
            n += sum(len(str(p).split()) for p in c.get("points") or [])
    return n


def needed(sc: dict) -> float:
    return BASE + PER_WORD * _panel_words(sc)


def apply(meta: dict, log=print, script: dict | None = None) -> dict:
    """Fügt Pausen in Stimme + Zeitplan ein. Gibt meta zurück (Audio-Datei wird ersetzt)."""
    pads = []
    for i, sc in enumerate(meta.get("scenes") or []):
        if sc.get("visual") not in PANELS:
            continue
        if sc.get("visual") == "versions" and script:  # Versionsliste steht im Skript, nicht in der Szene
            sc = {**sc, "items": list(script.get("affected") or [])[:4] + list(script.get("fixed") or [])[:6]}
        have = sc["end"] - sc["start"]
        want = needed(sc)
        if want > have + 0.2:
            pads.append((sc["end"], round(min(MAX_PAD, want - have), 2), i))
    if not pads:
        return meta
    wav = Path(meta["audio"])
    out = wav.with_name(wav.stem + "_lz.wav")
    import wave
    import numpy as np
    sr = 48000
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.int16)
    chunks, last = [], 0
    for t, pad, _ in sorted(pads):  # Stille an den Szenenenden einsetzen
        cut = int(round(t * sr))
        chunks += [a[last:cut], np.zeros(int(round(pad * sr)), dtype=np.int16)]
        last = cut
    chunks.append(a[last:])
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(np.concatenate(chunks).tobytes())

    def shift(t: float) -> float:
        return t + sum(p for at, p, _ in pads if t >= at - 1e-6)

    for sc in meta["scenes"]:
        s0, e0 = sc["start"], sc["end"]
        sc["start"] = shift(s0)
        sc["end"] = shift(e0)  # Pause am Szenenende gehört zu dieser Szene (Grafik bleibt stehen)
    for key in ("words", "heard"):
        for w in meta.get(key) or []:
            w["start"], w["end"] = shift(w["start"]), shift(w["end"])
    meta["duration"] = round(meta["duration"] + sum(p for _, p, _ in pads), 3)
    meta["audio"] = str(out)
    for _, p, i in pads:
        log(f"Lesezeit-Agent: Szene {i + 1} ({meta['scenes'][i].get('visual')}) +{p:.1f} s stehen lassen")
    return meta
