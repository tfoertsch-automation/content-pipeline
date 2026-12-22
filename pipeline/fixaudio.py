"""Ton-Nachbesserung für ein bereits freigegebenes Video (ohne neue Version, ohne KI):
Videos aus dem Release laden, Ende weich ausblenden + Rausch-Wächter, Release-Dateien ersetzen, nach Telegram schicken.
Aufruf: FIX_DAY=2026-12-22 FIX_KIND=threat python -m pipeline.fixaudio"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import endnoise, telegram

REPO = "tfoertsch-automation/content-pipeline"


def main() -> int:
    day, kind = os.environ["FIX_DAY"], os.environ.get("FIX_KIND", "threat")
    prod = json.loads(Path(f"state/{day}/{'production_explain.json' if kind == 'explain' else 'production.json'}").read_text())
    v = prod["versions"][-1]
    tag = v["release"].rsplit("/", 1)[-1]
    tmp = Path(tempfile.mkdtemp())
    subprocess.run(["gh", "release", "download", tag, "-p", "*.mp4", "-p", "timing_*.json", "-p", "voice_*.wav",
                    "-D", str(tmp), "--repo", REPO], check=True)
    out = []
    for lang in ("de", "en"):
        vid = next(tmp.glob(f"*_{lang}.mp4"))
        words = [w for w in json.loads((tmp / f"timing_{lang}.json").read_text())["words"] if any(c.isalnum() for c in w["text"])]
        we = float(words[-1]["end"])
        if os.environ.get("FIX_FROM_VOICE") == "1":  # Ton frisch aus der Original-Stimme (frühere Nachbesserung zurücknehmen)
            voice = tmp / f"voice_{lang}.wav"
            fresh = vid.with_name(vid.stem + "_fresh.mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(vid), "-i", str(voice), "-filter_complex",
                            "[1:a]apad[a]", "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                            "-ar", "48000", "-shortest", "-movflags", "+faststart", str(fresh)], check=True)
            fresh.replace(vid)
        we = endnoise.soften_tail(vid, we)
        r = endnoise.clean(vid, video=True, not_before=we)
        left = endnoise.find_cut(endnoise._pcm(vid), None)
        print(f"{lang}: Stimme endet {we:.2f} s, weich ab {we - 0.12:.2f} s, Wächter {r}, Rest {left}")
        out.append((lang, vid))
    subprocess.run(["gh", "release", "upload", tag, *[str(p) for _, p in out], "--clobber", "--repo", REPO], check=True)
    name = "Bug des Tages" if kind == "threat" else "Erklärvideo"
    telegram.send(f"🔧 <b>{name} {day[8:10]}.{day[5:7]}. – Ton nachgebessert</b>\nDas Zischen in der letzten Sekunde ist "
                  "weg (Ende weich ausgeblendet). Bild, Text und Freigabe bleiben gleich – bitte diese Dateien hochladen.")
    for lang, p in out:
        telegram.send_file(p, f"{'🇩🇪' if lang == 'de' else '🇬🇧'} {name} – korrigierter Ton", "video",
                           name=f"Bitey_{day}_{'Bug-des-Tages' if kind == 'threat' else 'Erklaervideo'}_{lang.upper()}_Ton-korrigiert.mp4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
