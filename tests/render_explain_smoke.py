"""Lokaler Render-Test für 'KEV erklärt' (ohne Netz)."""
import subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import render, tts

script = {"format": "explain", "ampel": "gruen", "scenes": [
    {"text": "Ist eine Lücke mit CVSS 9,8 immer ein Notfall?", "keyword": "Immer ein Notfall?", "display": "question", "expression": "skeptic", "visual": "mascot"},
    {"text": "Drei Werte helfen dir: CVSS, EPSS und KEV.", "keyword": "Drei Werte", "display": "shield", "expression": "neutral", "visual": "compare",
     "columns": [{"title": "CVSS", "subtitle": "Wie schlimm?", "points": ["Schweregrad", "0 bis 10"]},
                 {"title": "EPSS", "subtitle": "Wie wahrscheinlich?", "points": ["Ausnutzung", "nächste 30 Tage"]},
                 {"title": "KEV", "subtitle": "Schon passiert?", "points": ["belegte Angriffe", "CISA-Katalog"]}]},
    {"text": "So priorisierst du: erst KEV prüfen, dann EPSS ansehen, danach CVSS und zuletzt den eigenen Kontext.", "keyword": "Reihenfolge", "display": "ampel", "expression": "neutral", "visual": "flow",
     "steps": ["KEV prüfen", "EPSS ansehen", "CVSS bewerten", "Kontext prüfen"]},
    {"text": "Merke: Exposition, Ausnutzung und Kritikalität zählen.", "keyword": "Merke", "display": "shield", "expression": "relief", "visual": "list",
     "list_title": "Merkliste", "items": ["Exposition im Internet", "Belegte Ausnutzung", "Kritikalität des Systems"]},
    {"text": "Wieder was gelernt. KEV.", "keyword": "KEV erklärt", "display": "shield", "expression": "relief", "visual": "mascot"}]}
wd = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rex"); wd.mkdir(parents=True, exist_ok=True)
t, scenes, words = 0.35, [], []
for sc in script["scenes"]:
    d = len(sc["text"].split()) * 0.36
    scenes.append({"start": t, "end": t + d, **sc}); words += tts._even_words(sc["text"], d, t); t += d + 0.18
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anoisesrc=d={t}:c=pink:a=0.2",
                "-ar", "48000", "-ac", "1", str(wd / "v.wav")], check=True)
meta = {"audio": str(wd / "v.wav"), "duration": t, "scenes": scenes, "words": words}
st = time.time()
render.render(meta, script, "de", "13.12.2026", "FIRST · CISA", wd / "explain_de.mp4")
print("Renderzeit", round(time.time() - st, 1), "s für", round(t, 1), "s Video")
print([(s["visual"], round(s["start"], 1), round(s["end"], 1)) for s in scenes])
