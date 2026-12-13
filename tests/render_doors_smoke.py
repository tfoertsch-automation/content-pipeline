"""Lokaler Render-Test für die Gebäude-Grafik (visual 'doors')."""
import subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import render, tts

D = {"main": "Haupteingang", "check": "Türsteher prüft Ausweis", "back": "Hintertür", "inside": "Admin-Bereich"}
script = {"format": "explain", "ampel": "gruen", "scenes": [
    {"text": "Am Haupteingang prüft der Türsteher jeden Ausweis, erst dann geht es in den Admin-Bereich.", "keyword": "Der Normalfall",
     "display": "shield", "expression": "neutral", "visual": "doors", "doors": {**D, "mode": "normal"}},
    {"text": "Der Angreifer meidet den Haupteingang und schlüpft durch die offene Hintertür direkt hinein.", "keyword": "Der Bypass",
     "display": "alert", "expression": "alarm", "visual": "doors", "doors": {**D, "back": "Offene Hintertür", "mode": "bypass"}},
    {"text": "Ein Update verriegelt die Hintertür. Wieder was gelernt.", "keyword": "Tür zu", "display": "shield",
     "expression": "relief", "visual": "doors", "doors": {**D, "back": "Hintertür verriegelt", "mode": "locked"}}]}
wd = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rdoor"); wd.mkdir(parents=True, exist_ok=True)
t, scenes, words = 0.35, [], []
for sc in script["scenes"]:
    d = len(sc["text"].split()) * 0.4
    scenes.append({"start": t, "end": t + d, **sc}); words += tts._even_words(sc["text"], d, t); t += d + 0.18
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono:d={t}",
                str(wd / "v.wav")], check=True)
meta = {"audio": str(wd / "v.wav"), "duration": t, "scenes": scenes, "words": words}
render.render(meta, script, "de", "13.12.2026", "CWE · CISA", wd / "doors_de.mp4")
print([(s["visual"], round(s["start"], 1), round(s["end"], 1)) for s in scenes])
