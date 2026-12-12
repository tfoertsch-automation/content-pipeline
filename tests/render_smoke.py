"""Lokaler Render-Test ohne Netz: Dummy-Stimme, gleichmäßige Wortzeiten."""
import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import render, tts

script = {"ampel": "rot", "cve": "CVE-2026-147577", "cvss": "9.8",
          "affected": ["FortiManager 8.0.1–8.0.2", "FortiManager 7.6.8", "FortiAnalyzer 8.0.1–8.0.2", "FortiAnalyzer 7.6.8"],
          "fixed": ["FortiManager 7.6.9 / 8.0.3", "FortiAnalyzer 7.6.9 / 8.0.3"],
          "mitigations": ["Update auf 7.6.3 / 7.4.7", "Admin-GUI nicht ins Internet", "Logs auf fremde Geräte prüfen"],
          "scenes": [
    {"text": "Hey Admins, euer FortiManager hat gerade Besuch von Angreifern.", "keyword": "FortiManager", "display": "alert", "expression": "alarm"},
    {"text": "Eine Lücke erlaubt die Übernahme ganz ohne Anmeldung.", "keyword": "Ohne Login", "display": "cve", "expression": "alarm",
     "visual": "terminal", "lines": ["$ send-crafted-request fmg.example.com", "> POST /jsonrpc  (no auth)", "[!] auth: bypassed", "[!] admin cmd executed"]},
    {"text": "Betroffen sind FortiManager sieben Punkt sechs und sieben Punkt vier.", "keyword": "Betroffen", "display": "alert", "expression": "neutral", "visual": "versions"},
    {"text": "Die CISA hat sie in den KEV-Katalog aufgenommen. Sie wird also aktiv ausgenutzt.", "keyword": "KEV ✓", "display": "kev", "expression": "neutral"},
    {"text": "Prüft, ob die Verwaltung aus dem Internet erreichbar ist, und patcht sofort.", "keyword": "Jetzt patchen", "display": "ampel", "expression": "neutral", "visual": "mitigations"},
    {"text": "Patch it. KEV.", "keyword": "Patch it.", "display": "shield", "expression": "relief"}]}
wd = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rt"); wd.mkdir(parents=True, exist_ok=True)
t, scenes, words = 0.35, [], []
for sc in script["scenes"]:
    d = len(sc["text"].split()) * 0.36
    scenes.append({"start": t, "end": t + d, **sc}); words += tts._even_words(sc["text"], d, t); t += d + 0.18
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                f"anoisesrc=d={t}:c=pink:a=0.2", "-ar", "48000", "-ac", "1", str(wd / "v.wav")], check=True)
meta = {"audio": str(wd / "v.wav"), "duration": t, "scenes": scenes, "words": words}
st = time.time()
out = render.render(meta, script, "de", "12.12.2026", "heise · CISA", wd / "test_de.mp4")
print("Renderzeit", round(time.time() - st, 1), "s für", round(t, 1), "s Video")
