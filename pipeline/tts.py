"""Stimme für KEV: Sprachausgabe mit Wortzeiten (für Untertitel und Szenenwechsel).

Primär: edge-tts (neuronale Stimmen, liefert Wortgrenzen). Natürlich, ruhig, etwas tiefer – kein Roboter-Effekt.
Ersatzweise: gleichmäßig verteilte Wortzeiten, falls keine Grenzen geliefert werden.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

# ruhige, sachliche Männerstimmen mit eher tiefer Stimmlage
VOICES = {"de": "de-DE-ConradNeural", "en": "en-US-ChristopherNeural"}
FALLBACK_VOICES = {"de": "de-DE-FlorianMultilingualNeural", "en": "en-US-AndrewMultilingualNeural"}
RATE = "+6%"
PITCH = "-4Hz"  # etwas tiefer, aber nicht dumpf
# nur sanfte Aufbereitung: Rumpeln weg, etwas Wärme, gleichmäßige Lautheit
VOICE_FX = "highpass=f=70,equalizer=f=180:t=q:w=1:g=1.5,loudnorm=I=-15:TP=-1.5:LRA=7"


async def _edge(text: str, voice: str, mp3: Path) -> list[dict]:
    import edge_tts
    words = []
    try:
        comm = edge_tts.Communicate(text, voice, rate=RATE, pitch=PITCH, boundary="WordBoundary")
    except TypeError:  # ältere Versionen ohne boundary-Parameter
        comm = edge_tts.Communicate(text, voice, rate=RATE, pitch=PITCH)
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({"text": chunk["text"], "start": chunk["offset"] / 1e7,
                              "end": (chunk["offset"] + chunk["duration"]) / 1e7})
    return words


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def _even_words(text: str, dur: float, offset: float) -> list[dict]:
    toks = text.split()
    total = sum(len(t) + 2 for t in toks) or 1
    t, out = offset, []
    for tok in toks:
        d = dur * (len(tok) + 2) / total
        out.append({"text": tok, "start": t, "end": t + d * 0.92})
        t += d
    return out


def synthesize(scenes: list[dict], lang: str, workdir: Path) -> dict:
    """Erzeugt eine WAV mit allen Szenen (+ kurze Pausen) und Szenen-/Wortzeiten."""
    workdir.mkdir(parents=True, exist_ok=True)
    pause = 0.18
    parts, timeline, words_all, t = [], [], [], 0.35  # kleiner Vorlauf
    silence = workdir / "sil.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", str(pause), str(silence)], check=True)
    lead = workdir / "lead.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", "0.35", str(lead)], check=True)
    parts.append(lead)
    for i, sc in enumerate(scenes):
        mp3 = workdir / f"s{i}.mp3"
        words = []
        for voice in (VOICES[lang], FALLBACK_VOICES[lang]):
            try:
                words = asyncio.run(_edge(sc["text"], voice, mp3))
                if mp3.exists() and mp3.stat().st_size > 1000:
                    break
            except Exception as e:  # noqa: BLE001
                print(f"TTS {voice} fehlgeschlagen: {e}")
        if not mp3.exists() or mp3.stat().st_size <= 1000:
            raise RuntimeError(f"Sprachausgabe fehlgeschlagen ({lang}, Szene {i+1})")
        wav = workdir / f"s{i}.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "24000", "-ac", "1", str(wav)],
                       check=True)
        dur = _duration(wav)
        if words:
            words = [{**w, "start": w["start"] + t, "end": w["end"] + t} for w in words]
        else:
            words = _even_words(sc["text"], dur, t)
        timeline.append({"start": t, "end": t + dur, **sc})
        words_all += words
        parts += [wav, silence]
        t += dur + pause
    concat = workdir / "concat.txt"
    concat.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    raw = workdir / "voice_raw.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
                    "-c", "copy", str(raw)], check=True)
    final = workdir / f"voice_{lang}.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", VOICE_FX, "-ar", "48000",
                    str(final)], check=True)
    total = _duration(final)
    meta = {"audio": str(final), "duration": total, "scenes": timeline, "words": words_all}
    (workdir / f"timing_{lang}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    return meta
