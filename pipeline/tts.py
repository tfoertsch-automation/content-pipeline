"""Stimme für KEV: natürliche, ruhige Sprachausgabe mit Wortzeiten (für Untertitel und Szenenwechsel).

1. Wahl: Gemini-TTS (sehr natürlich, per Regieanweisung steuerbar). Ein Aufruf pro Sprache; die Wortzeiten
   kommen aus einer Spracherkennung (faster-whisper), die gegen das Skript abgeglichen wird.
2. Ersatz: edge-tts (neuronale Stimme, liefert Wortgrenzen selbst) – ohne künstliche Tonhöhenänderung.
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import json
import os
import re
import subprocess
from pathlib import Path

import requests

# --- Gemini-TTS
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_VOICE = {"de": "Charon", "en": "Charon"}  # "Informative": ruhig, klar, eher tief
# kurze Stilangabe (lange Anweisungen liest das Modell sonst mit vor)
DIRECTION = {"de": "Sprich ruhig, sachlich und klar, mit warmer, eher tiefer Stimme:",
             "en": "Say calmly, clearly and factually, with a warm, slightly low voice:"}
PREFERRED_TTS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]

# --- edge-tts (Ersatz)
VOICES = {"de": "de-DE-FlorianMultilingualNeural", "en": "en-US-AndrewMultilingualNeural"}
FALLBACK_VOICES = {"de": "de-DE-ConradNeural", "en": "en-US-ChristopherNeural"}
RATE = "+4%"

# nur sanfte Aufbereitung: Rumpeln weg, etwas Wärme, gleichmäßige Lautheit
VOICE_FX = "highpass=f=70,lowpass=f=11000,equalizer=f=180:t=q:w=1:g=1.5,loudnorm=I=-15:TP=-1.5:LRA=7"
# lange Sprechpausen auf max. ~0,3 s kürzen (Shorts-Tempo), kurze Pausen bleiben natürlich
PAUSE_FX = "silenceremove=stop_periods=-1:stop_duration=0.32:stop_threshold=-42dB:stop_silence=0.28"
LEAD = 0.35
MAX_SPEECH = 56.0  # Sekunden Sprache -> Video bleibt unter ~58 s


def _run(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)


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


def _env(wav: Path, sr: int = 16000):
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, dtype=np.float32), sr


def trim_tail(wav: Path) -> float:
    """Schneidet alles nach dem letzten stimmhaften Laut ab und blendet weich aus.

    Stimmhaft = Pegel > -36 dB, geringe spektrale Flachheit UND Schwerpunkt < 3,5 kHz. Rauschen/Zischen
    (TTS-Artefakte, Atmer) liegt hoch und ist flach. Danach bleiben max. 90 ms für einen Endkonsonanten,
    der mit ausgeblendet wird."""
    import numpy as np
    a, sr = _env(wav)
    hop = sr // 50  # 20 ms
    freqs = np.fft.rfftfreq(hop, 1 / sr)
    last = 0
    for i in range(0, len(a) - hop, hop):
        seg = a[i:i + hop]
        rms = 20 * np.log10(np.sqrt(float(np.mean(seg * seg))) + 1e-9)
        if rms < -36:
            continue
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) + 1e-9
        flat = float(np.exp(np.mean(np.log(sp))) / np.mean(sp))
        cen = float((sp ** 2 * freqs).sum() / (sp ** 2).sum())
        if flat < 0.45 and cen < 3500:
            last = i + hop
    if last == 0:
        return _duration(wav)
    end = last / sr + 0.09
    total = _duration(wav)
    if end >= total - 0.02:
        end = total
    tmp = wav.with_name(wav.stem + "_cut.wav")
    fade = 0.14
    _run("-i", wav, "-t", f"{end:.3f}", "-af",
         f"afade=t=out:st={max(0, end - fade):.3f}:d={fade},apad=pad_dur=0.05", tmp)
    tmp.replace(wav)
    return _duration(wav)


def cut_after_last_word(wav: Path, last_end: float) -> float:
    """Alles nach dem letzten Skript-Wort entfernen (TTS hängt manchmal Laute/Rauschen an, auch nach einer Pause):
    an der ersten Stille (>= 60 ms unter -45 dB) nach dem Wortende schneiden und kurz ausblenden."""
    import numpy as np
    a, sr = _env(wav)
    hop = sr // 100
    n = len(a) // hop
    env = 20 * np.log10(np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    i0 = max(0, int((last_end - 0.05) * 100))
    cut, run = None, 0
    for k in range(i0, min(n, i0 + 60)):
        run = run + 1 if env[k] < -45 else 0
        if run >= 6:
            cut = (k - run + 1) * 0.01 + 0.03
            break
    if cut is None:
        cut = last_end + 0.35
    total = _duration(wav)
    if cut >= total - 0.05:
        return total
    tmp = wav.with_name(wav.stem + "_end.wav")
    _run("-i", wav, "-t", f"{cut:.3f}", "-af", f"afade=t=out:st={max(0, cut - 0.08):.3f}:d=0.08,apad=pad_dur=0.05", tmp)
    tmp.replace(wav)
    return _duration(wav)


def snap_words(words: list[dict], wav: Path) -> list[dict]:
    """Whisper setzt Wortanfänge oft in die Sprechpause davor (bis 0,7 s zu früh) -> auf den
    tatsächlichen Stimmeinsatz innerhalb des Worts verschieben, damit Bild und Ton synchron sind."""
    import numpy as np
    a, sr = _env(wav)
    hop = sr // 100  # 10 ms
    n = len(a) // hop
    env = 20 * np.log10(np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    out = []
    for w in words:
        i0, i1 = int(w["start"] * 100), max(int(w["start"] * 100) + 1, int(w["end"] * 100))
        seg = env[i0:min(i1, n)]
        # Pause (>= 120 ms unter -45 dB) im ersten Teil des Worts? -> Wort beginnt erst danach
        k0, run = 0, 0
        for k, v in enumerate(seg[: max(1, int(len(seg) * 0.7))]):
            run = run + 1 if v < -45 else 0
            if run >= 12:
                k0 = k + 1
        loud = np.nonzero(seg[k0:] > -30)[0]
        st = w["start"] + ((k0 + loud[0]) * 0.01 if len(loud) else 0)
        st = min(st, w["end"] - 0.05) if w["end"] - w["start"] > 0.1 else st
        out.append({**w, "start": round(max(w["start"], st), 3)})
    return out


def snap_scene_starts(timeline: list[dict], words: list[dict], owner: list[int], wav: Path) -> list[str]:
    """Szenenwechsel auf den echten Stimmeinsatz legen (01.01. Erklärvideo v2: align() verteilte ein abweichend
    erkanntes Wortpaar über die Sprechpause -> CTA-Szene 0,47 s vor der Stimme, nächste Szene 0,26 s danach;
    Qualitäts-Tor „Untertitel-Sync“). Gleiche Einsatz-Regel wie qa.audio_checks: Pause ≥ 120 ms, dann anhaltender Ton."""
    import numpy as np
    a, sr = _env(wav)
    hop = sr // 100
    n = len(a) // hop
    if n < 10:
        return []
    env = 20 * np.log10(np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)

    def onset_near(t: float) -> float | None:
        i0, i1 = max(0, int((t - 0.6) * 100)), min(n, int((t + 0.8) * 100))
        best, quiet = None, 0
        for k in range(i0, i1):
            v = env[k]
            if v < -45:
                quiet += 1
                continue
            if quiet >= 12 and v > -30 and int((env[k:k + 10] > -40).sum()) >= 6:
                if best is None or abs(k / 100 - t) < abs(best - t):
                    best = k / 100
            if v > -30:
                quiet = 0
        return best

    fixes = []
    for i in range(1, len(timeline)):
        st = timeline[i]["start"]
        on = onset_near(st)
        if on is None or abs(on - st) < 0.08 or on <= timeline[i - 1]["start"] + 0.3:
            continue
        timeline[i]["start"] = on
        for w, o in zip(words, owner):
            if o == i:  # erstes Wort der Szene mitziehen, Reihenfolge erhalten
                w["start"] = on
                w["end"] = max(w["end"], on + 0.05)
                break
        fixes.append(f"Szene {i + 1}: {st:.2f} → {on:.2f} s")
    if fixes:
        print("Szenenwechsel auf Stimmeinsatz gelegt: " + "; ".join(fixes))
    return fixes


# ------------------------------------------------------------------ Gemini
def _tts_models(key: str) -> list[str]:
    r = requests.get(f"{GEMINI_API}/models", headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
    r.raise_for_status()
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", []) if "tts" in m["name"]]
    return [n for n in PREFERRED_TTS if n in names] + sorted([n for n in names if n not in PREFERRED_TTS],
                                                             reverse=True)


def _gemini_tts(text: str, lang: str, out_wav: Path) -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("kein GEMINI_API_KEY")
    errors = []
    import time
    models = _tts_models(key)[:3]
    if models:
        models = [models[0]] * 3 + models[1:]  # Wunschmodell bis zu 3x versuchen -> gleicher Klang
    for attempt, model in enumerate(models):
        body = {
            "contents": [{"parts": [{"text": f"{DIRECTION[lang]} {text}"}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                                     "voiceName": GEMINI_VOICE[lang]}}}},
        }
        r = requests.post(f"{GEMINI_API}/models/{model}:generateContent", headers={"x-goog-api-key": key},
                          json=body, timeout=240)
        if r.status_code != 200:
            errors.append(f"{model}: HTTP {r.status_code}")
            if r.status_code == 429 and attempt < 2:
                time.sleep(30 * (attempt + 1))
            continue
        try:
            part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        except (KeyError, IndexError) as e:
            errors.append(f"{model}: keine Audiodaten ({e})")
            continue
        pcm = base64.b64decode(part["data"])
        m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
        rate = int(m.group(1)) if m else 24000
        raw = out_wav.with_suffix(".pcm")
        raw.write_bytes(pcm)
        _run("-f", "s16le", "-ar", rate, "-ac", 1, "-i", raw, out_wav)
        raw.unlink(missing_ok=True)
        return model
    raise RuntimeError("Gemini-TTS nicht verfügbar: " + "; ".join(errors))


# --- Zahlen für die Stimme ausschreiben (Redaktion 26.12.: Gemini-TTS sprach „27.3.1“ als „zweiundsiebzig Punkt
# drei Punkt eins“ – im Deutschen werden Einer und Zehner vertauscht gesprochen, das Modell verdreht das bei
# Ziffern). Nur der Text an die Stimme ändert sich; Untertitel und Grafiken zeigen weiter Ziffern.
_DE_ONES = ["null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf",
            "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
_DE_TENS = ["", "", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]


def de_number(n: int) -> str:
    """Ganze Zahl 0–9999 als deutsches Zahlwort (21 -> einundzwanzig, 2026 -> zweitausendsechsundzwanzig)."""
    if n < 20:
        return _DE_ONES[n]
    if n < 100:
        e, z = n % 10, n // 10
        return (("ein" if e == 1 else _DE_ONES[e]) + "und" if e else "") + _DE_TENS[z]
    if n < 1000:
        h, r = divmod(n, 100)
        return ("ein" if h == 1 else _DE_ONES[h]) + "hundert" + (de_number(r) if r else "")
    if n < 10000:
        t, r = divmod(n, 1000)
        return ("ein" if t == 1 else _DE_ONES[t]) + "tausend" + (de_number(r) if r else "")
    return " ".join(_DE_ONES[int(c)] for c in str(n))


def _de_version(m: re.Match) -> str:
    parts = m.group(0).split(".")
    if all(len(p) == 3 for p in parts[1:]):  # Tausenderpunkt („1.000“) – keine Version
        return m.group(0)
    if len(parts) == 3 and len(parts[2]) == 4:  # Datum („26.12.2026“)
        return m.group(0)
    return " Punkt ".join(de_number(int(p)) if len(p) <= 4 else " ".join(_DE_ONES[int(c)] for c in p) for p in parts)


def _de_cve(m: re.Match) -> str:
    year, num = m.group(1), m.group(2)
    return f"CVE {de_number(int(year))}, {' '.join(_DE_ONES[int(c)] for c in num)}"


def speech_text(text: str, lang: str) -> str:
    """Text so, wie die Stimme ihn bekommt: deutsche Versionsnummern und CVE-Kennungen ausgeschrieben."""
    if lang != "de":
        return text
    text = re.sub(r"\bCVE-(\d{4})-(\d{4,7})\b", _de_cve, text)
    return re.sub(r"(?<![\d.])\d{1,4}(?:\.\d{1,4})+(?![\d])", _de_version, text)


_WHISPER = None


def _transcribe_words(wav: Path, lang: str) -> list[dict]:
    global _WHISPER
    from faster_whisper import WhisperModel
    if _WHISPER is None:
        _WHISPER = WhisperModel(os.environ.get("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
    # Audio selbst dekodieren (16 kHz mono float32) – umgeht Versionskonflikte mit PyAV
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, dtype=np.float32).copy()
    segs, _ = _WHISPER.transcribe(audio, language=lang, word_timestamps=True, vad_filter=False, beam_size=1)
    words = [{"text": w.word.strip(), "start": float(w.start), "end": float(w.end)} for s in segs for w in s.words]
    return snap_words(words, wav)


def _norm(w: str) -> str:
    return re.sub(r"[^0-9a-zäöüß]+", "", w.lower())


def align(script_tokens: list[str], heard: list[dict], total: float) -> list[dict]:
    """Ordnet jedem Skript-Wort eine Zeit zu.

    Gleiche Wörter -> Zeit des gehörten Worts. Abweichende Stellen (z. B. "KEV" als "Kev" erkannt, Zahlen) ->
    auf die Zeitspanne der dort tatsächlich gehörten Wörter verteilt, nicht in Sprechpausen hinein."""
    a = [_norm(t) for t in script_tokens]
    b = [_norm(h["text"]) for h in heard]
    times: list = [None] * len(a)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                h = heard[j1 + k]
                times[i1 + k] = (h["start"], h["end"])
        elif tag == "replace":
            span = heard[j1:j2]
            if i2 - i1 == j2 - j1:
                for k in range(i2 - i1):
                    times[i1 + k] = (span[k]["start"], span[k]["end"])
            else:
                t0, t1 = span[0]["start"], span[-1]["end"]
                lens = [len(script_tokens[k]) + 2 for k in range(i1, i2)]
                acc = t0
                for k, ln in zip(range(i1, i2), lens):
                    d = (t1 - t0) * ln / sum(lens)
                    times[k] = (acc, acc + d * 0.95)
                    acc += d
    # verbleibende Lücken (nichts gehört, z. B. Gedankenstrich): kurz vor das nächste bekannte Wort setzen
    for i in range(len(a)):
        if times[i] is None:
            nxt = next((times[j][0] for j in range(i + 1, len(a)) if times[j] is not None), None)
            prv = times[i - 1][1] if i > 0 and times[i - 1] else (heard[0]["start"] if heard else LEAD)
            st = nxt if nxt is not None else prv
            times[i] = (st, st + 0.01)
    return [{"text": tok, "start": s, "end": e} for tok, (s, e) in zip(script_tokens, times)]


def _first_script_time(tokens: list[str], heard: list[dict], lang: str = "de") -> float | None:
    """Zeitpunkt, an dem das eigentliche Skript beginnt (falls die Stilangabe mitgesprochen wurde)."""
    a = [_norm(t) for t in tokens[:12]]
    b = [_norm(h["text"]) for h in heard]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    blocks = [blk for blk in sm.get_matching_blocks() if blk.size >= 2 or (blk.size == 1 and blk.a < 3)]
    if not blocks:
        return None
    blk = blocks[0]
    if blk.a == 0:
        return heard[blk.b]["start"]
    # Wörter davor wurden anders erkannt (z. B. "Forti Manager"): zurückgehen, aber nicht in die Stilangabe
    instr = {_norm(w) for w in DIRECTION[lang].split()}
    k = max(0, blk.b - blk.a - 1)
    while k < blk.b and _norm(heard[k]["text"]) in instr:
        k += 1
    return heard[k]["start"]


def _synth_gemini(scenes: list[dict], lang: str, workdir: Path, max_speech: float = 56.0) -> dict:
    text = " ".join(sc["text"] for sc in scenes)  # ein Fließtext -> kürzere Pausen zwischen Szenen
    tokens, owner = [], []
    for i, sc in enumerate(scenes):
        for tok in sc["text"].split():
            tokens.append(tok)
            owner.append(i)
    raw = workdir / "gemini_raw.wav"
    model = _gemini_tts(speech_text(text, lang), lang, raw)
    # Mitgesprochene Stilangabe am Anfang erkennen und abschneiden
    heard_raw = _transcribe_words(raw, lang)
    cut = _first_script_time(tokens, heard_raw, lang)
    trimmed = workdir / "gemini_trim.wav"
    if cut and cut > 0.6:
        _run("-ss", f"{max(0.0, cut - 0.15):.2f}", "-i", raw, trimmed)
    else:
        trimmed = raw
    padded = workdir / "voice_raw.wav"
    _run("-i", trimmed, "-af", f"adelay={int(LEAD*1000)}:all=1,apad=pad_dur=0.2", "-ar", 24000, "-ac", 1, padded)
    final = workdir / f"voice_{lang}.wav"
    _run("-i", padded, "-af", f"{PAUSE_FX},{VOICE_FX}", "-ar", 48000, final)
    total = trim_tail(final)
    if total > max_speech:  # sanft beschleunigen (tonhöhenneutral), max. 12 %
        tempo = min(1.12, total / max_speech)
        fast = workdir / "voice_fast.wav"
        _run("-i", final, "-af", f"atempo={tempo:.3f}", fast)
        fast.replace(final)
        total = _duration(final)
    heard = _transcribe_words(final, lang)
    words = align(tokens, heard, total)
    if words:  # Artefakte nach dem letzten Wort entfernen
        total = cut_after_last_word(final, max(w["end"] for w in words[-3:]))
        words = [{**w, "end": min(w["end"], total)} for w in words]
        heard = [h for h in heard if h["start"] < total]
    timeline = []
    for i, sc in enumerate(scenes):
        ws = [w for w, o in zip(words, owner) if o == i]
        timeline.append({"start": ws[0]["start"] if ws else 0, "end": ws[-1]["end"] if ws else 0, **sc})
    snap_scene_starts(timeline, words, owner, final)
    for i in range(len(timeline) - 1):  # Szenen lückenlos aneinander
        timeline[i]["end"] = max(timeline[i]["end"], timeline[i + 1]["start"] - 0.05)
    heard_set = {_norm(h["text"]) for h in heard}
    matched = sum(1 for t in tokens if _norm(t) in heard_set)
    ratio = round(matched / max(1, len(tokens)), 2)
    if ratio < 0.45:
        raise RuntimeError(f"Gemini-Audio passt nicht zum Skript (Abgleich {ratio:.0%})")
    return {"audio": str(final), "duration": total, "scenes": timeline, "words": words, "heard": heard,
            "engine": model, "voice": GEMINI_VOICE[lang], "align_ratio": ratio,
            "trimmed": round(cut, 2) if cut and cut > 0.6 else 0}


# ------------------------------------------------------------------ edge-tts (Ersatz)
async def _edge(text: str, voice: str, mp3: Path) -> list[dict]:
    import edge_tts
    words = []
    try:
        comm = edge_tts.Communicate(text, voice, rate=RATE, boundary="WordBoundary")
    except TypeError:
        comm = edge_tts.Communicate(text, voice, rate=RATE)
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({"text": chunk["text"], "start": chunk["offset"] / 1e7,
                              "end": (chunk["offset"] + chunk["duration"]) / 1e7})
    return words


def _synth_edge(scenes: list[dict], lang: str, workdir: Path) -> dict:
    pause = 0.2
    silence, lead = workdir / "sil.wav", workdir / "lead.wav"
    _run("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", pause, silence)
    _run("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", LEAD, lead)
    parts, timeline, words_all, t, used = [lead], [], [], LEAD, ""
    for i, sc in enumerate(scenes):
        mp3 = workdir / f"s{i}.mp3"
        words = []
        for voice in (VOICES[lang], FALLBACK_VOICES[lang]):
            try:
                words = asyncio.run(_edge(sc["text"], voice, mp3))
                if mp3.exists() and mp3.stat().st_size > 1000:
                    used = voice
                    break
            except Exception as e:  # noqa: BLE001
                print(f"TTS {voice} fehlgeschlagen: {e}")
        if not mp3.exists() or mp3.stat().st_size <= 1000:
            raise RuntimeError(f"Sprachausgabe fehlgeschlagen ({lang}, Szene {i+1})")
        wav = workdir / f"s{i}.wav"
        _run("-i", mp3, "-ar", 24000, "-ac", 1, wav)
        dur = _duration(wav)
        words = [{**w, "start": w["start"] + t, "end": w["end"] + t} for w in words] if words \
            else _even_words(sc["text"], dur, t)
        timeline.append({"start": t, "end": t + dur, **sc})
        words_all += words
        parts += [wav, silence]
        t += dur + pause
    concat = workdir / "concat.txt"
    concat.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    raw = workdir / "voice_raw.wav"
    _run("-f", "concat", "-safe", 0, "-i", concat, "-c", "copy", raw)
    final = workdir / f"voice_{lang}.wav"
    _run("-i", raw, "-af", VOICE_FX, "-ar", 48000, final)
    return {"audio": str(final), "duration": trim_tail(final), "scenes": timeline, "words": words_all,
            "engine": "edge-tts", "voice": used}


def _speakable(scenes: list[dict]) -> list[dict]:
    """Schleifen-Ende endet mit „:“ – für die Stimme als Punkt, sonst haucht die TTS am Ende nach (hörbares Rauschen)."""
    if scenes and scenes[-1].get("text", "").rstrip().endswith((":", "…", "-", "–")):
        t = scenes[-1]["text"].rstrip().rstrip(":…-–").rstrip()
        # Brücke nach Gedankenstrich („… aus – also nochmal“): für die Stimme mit Komma anhängen. Redaktion 26.12. v5:
        # am Gedankenstrich machte die TTS 0,6 s Satzpause, die Brücke stand dadurch fast abgesetzt.
        t = re.sub(r"\s+[–—-]\s+(?=\S+(?:\s+\S+){0,3}$)", ", ", t)
        scenes = [*scenes[:-1], {**scenes[-1], "text": t + "."}]
    return scenes


def _restore_bridge(meta: dict, orig: list[dict]) -> None:
    """Redaktion 02.01.2027: Die Stimme spricht das Schleifen-Ende mit Punkt, der Untertitel zeigte dadurch
    „Und deshalb gilt.“ – ein abgeschlossener Satz statt Überleitung. Im Bild (Untertitel, Szenentext) gilt wieder der
    Doppelpunkt des Skripts."""
    if not orig or not str(orig[-1].get("text", "")).rstrip().endswith(":"):
        return
    tl = meta.get("scenes") or []
    if tl:
        tl[-1]["text"] = orig[-1]["text"]
    ws = meta.get("words") or []
    if ws and ws[-1].get("text", "").endswith((".", "…")):
        ws[-1]["text"] = ws[-1]["text"].rstrip(".…") + ":"


def synthesize(scenes: list[dict], lang: str, workdir: Path, max_speech: float = MAX_SPEECH) -> dict:
    orig = scenes
    scenes = _speakable(scenes)
    workdir.mkdir(parents=True, exist_ok=True)
    meta, reason = None, ""
    if os.environ.get("TTS_ENGINE", "gemini") == "gemini":
        try:
            meta = _synth_gemini(scenes, lang, workdir, max_speech)
            if meta.get("align_ratio", 0) < 0.5:
                print(f"Abgleich unsicher ({meta['align_ratio']}) – Untertitel-Zeiten teils geschätzt")
        except Exception as e:  # noqa: BLE001
            import traceback
            reason = f"{type(e).__name__}: {e}"[:300]
            print(f"Gemini-TTS nicht nutzbar, nehme edge-tts: {reason}\n{traceback.format_exc()[-800:]}")
            meta = None
    else:
        reason = "TTS_ENGINE != gemini"
    if meta is None:
        meta = _synth_edge(scenes, lang, workdir)
        meta["fallback_reason"] = reason
    _restore_bridge(meta, orig)
    (workdir / f"timing_{lang}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    return meta
