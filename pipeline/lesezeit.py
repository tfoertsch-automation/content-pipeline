"""Lesezeit-Agent: Grafiken mit viel Text (Vergleich, Liste, Ablauf, Tipps, Versionen) bleiben lange genug stehen.
Ist eine solche Szene kürzer als die Lesezeit ihrer Einblendungen, wird am Szenenende eine kurze Sprechpause
eingefügt – Stimme, Untertitel und Szenen verschieben sich entsprechend. So muss niemand pausieren.

Redaktion 26.12. („Das Video hängt zwischendurch“): 2,5 s Stille + stehende Versionsgrafik = 11 s Standbild, das
wirkte wie ein Hänger. Deshalb: Pause höchstens so lang, dass die gesamte Sprechpause ≤ MAX_GAP bleibt, und die
Lesezeit zählt nur, was die Grafik wirklich zeigt (Versionsliste: 2 betroffene Zeilen bei > 3 Fix-Versionen, „/“
ist kein Wort). Reicht das nicht, meldet die Schlussabnahme (scorecard) die Szene – Text kürzen statt Stille."""
from __future__ import annotations

import subprocess
from pathlib import Path

PANELS = ("compare", "list", "flow", "mitigations", "versions", "analogy")
BASE, PER_WORD, MAX_PAD = 2.0, 0.4, 0.8
MAX_GAP = 1.2  # längste Sprechpause (natürliche Pause + Lesezeit-Pause) in Sekunden


def _wc(x) -> int:
    return len([w for w in str(x).split() if any(ch.isalnum() for ch in w)])


def version_items(script: dict) -> list[str]:
    """Genau die Zeilen, die render._panel für „versions“ zeigt."""
    fixed = list(script.get("fixed") or [])[:6]
    n_aff = 2 if len(fixed) > 3 else 4
    return list(script.get("affected") or [])[:n_aff] + fixed


def _panel_words(sc: dict) -> int:
    n = _wc(sc.get("list_title", ""))
    for k in ("items", "steps", "mitigations"):
        n += sum(_wc(x) for x in sc.get(k) or [])
    for c in sc.get("columns") or []:
        if isinstance(c, dict):
            n += _wc(c.get("title", "")) + _wc(c.get("subtitle", ""))
            n += sum(_wc(p) for p in c.get("points") or [])
    return n


def needed(sc: dict) -> float:
    return BASE + PER_WORD * _panel_words(sc)


def _quiet_point(a, sr: int, t: float, win: tuple[float, float]) -> float:
    """Leisester 20-ms-Punkt im Fenster [Wortende, nächstes Wort] – die Pause landet in einer echten Sprechpause."""
    import numpy as np
    lo, hi = max(0.0, min(win)), max(win)
    hop = int(0.02 * sr)
    best, best_t = None, t
    x = lo
    while x <= hi and int(x * sr) + hop <= len(a):
        seg = a[int(x * sr):int(x * sr) + hop].astype(np.float64)
        e = float(np.mean(seg ** 2))
        if best is None or e < best - 1e-9:
            best, best_t = e, x + 0.01
        x += 0.01
    return min(best_t, len(a) / sr)


def apply(meta: dict, log=print, script: dict | None = None) -> dict:
    """Fügt Pausen in Stimme + Zeitplan ein. Gibt meta zurück (Audio-Datei wird ersetzt)."""
    pads = []
    for i, sc in enumerate(meta.get("scenes") or []):
        if sc.get("visual") not in PANELS:
            continue
        if sc.get("visual") == "versions" and script:  # Versionsliste steht im Skript, nicht in der Szene
            sc = {**sc, "items": version_items(script)}
        have = sc["end"] - sc["start"]
        want = needed(sc)
        scs = meta["scenes"]
        if want > have + 0.2:
            # vorhandene Sprechpause bis zum nächsten Wort mitrechnen: zusammen nie länger als MAX_GAP
            words = [w for w in (meta.get("words") or []) if sc["start"] <= w["start"] < sc["end"] + 0.01]
            last = max((w["end"] for w in words), default=sc["end"])
            nxt = scs[i + 1]["start"] if i + 1 < len(scs) else sc["end"]
            room = max(0.0, MAX_GAP - max(0.0, nxt - last))
            pad = round(min(MAX_PAD, want - have, room), 2)
            if i + 1 == len(scs) and (script or {}).get("loop"):
                continue  # Schleifen-Ende: Brücke führt direkt in den Hook, dort keine Pause
            if pad >= 0.1:
                # Einfügepunkt: nach dem letzten gesprochenen Wort der Szene, nie mitten im Wort (Redaktion 26.12.:
                # das Szenenende aus dem Zeitplan lag in „nochmal“, 0,56 s Stille zerriss das Wort → „noch … mal“)
                at = max(sc["end"], last)
                pads.append((at, pad, i, (last, nxt if i + 1 < len(scs) else last + 0.3)))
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
    pads = [(_quiet_point(a, sr, t, win), pad, i) for t, pad, i, win in pads]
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
    for at, p, i in pads:  # Einfügepunkt kann nach dem geplanten Szenenende liegen: Pause trotzdem dieser Szene geben
        sc = meta["scenes"][i]
        sc["end"] = max(sc["end"], shift(at))
        if i + 1 < len(meta["scenes"]):
            meta["scenes"][i + 1]["start"] = max(meta["scenes"][i + 1]["start"], sc["end"])
    for key in ("words", "heard"):
        for w in meta.get(key) or []:
            w["start"], w["end"] = shift(w["start"]), shift(w["end"])
    meta["duration"] = round(meta["duration"] + sum(p for _, p, _ in pads), 3)
    meta["audio"] = str(out)
    # merken, damit eine spätere Version die Stimme ohne diese Pausen wiederverwenden kann (sonst addieren sie sich)
    meta["lesezeit_pads"] = [[round(at, 4), p] for at, p, _ in sorted(pads)]
    for _, p, i in pads:
        log(f"Lesezeit-Agent: Szene {i + 1} ({meta['scenes'][i].get('visual')}) +{p:.1f} s stehen lassen")
    return meta


def undo(meta: dict, work: Path, log=print) -> dict:
    """Pausen einer Vorversion wieder entfernen (Stimme aus dem Release ist die mit Lesezeit-Pausen).
    Redaktion 26.12.: sonst würden die Pausen bei jeder übernommenen Stimme erneut eingefügt."""
    pads = meta.pop("lesezeit_pads", None) or []
    if not pads:
        return meta
    import wave
    import numpy as np
    sr = 48000
    wav = Path(meta["audio"])
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.int16)
    keep, pos, before = [], 0, 0.0
    for at, p in pads:
        s0 = int(round((at + before) * sr))
        keep.append(a[pos:s0])
        pos = s0 + int(round(p * sr))
        before += p
    keep.append(a[pos:])
    out = Path(work) / (wav.stem + "_ohne_lz.wav")
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(np.concatenate(keep).tobytes())

    def unshift(t: float) -> float:
        d, acc = 0.0, 0.0
        for at, p in pads:
            if t >= at + acc + p - 1e-6:
                d += p
            elif t > at + acc:
                d += t - (at + acc)
            acc += p
        return t - d

    for key in ("words", "heard", "scenes"):
        for w in meta.get(key) or []:
            w["start"], w["end"] = unshift(w["start"]), unshift(w["end"])
    meta["duration"] = round(meta["duration"] - sum(p for _, p in pads), 3)
    meta["audio"] = str(out)
    log(f"Lesezeit-Pausen der Vorversion entfernt ({len(pads)})")
    return meta
