"""Vorbild-Agent (Tipp aus dem MarcIt-Video): einmal pro Woche erfolgreiche Security-/Tech-Shorts der letzten
7 Tage suchen, die Top-Videos von Gemini sekundengenau zerlegen lassen (was passiert wann, warum bleiben Leute dran)
und daraus Muster ableiten – keine Kopie, nur was funktioniert. Ergebnis: state/analytics/vorbild.json, das die
Skript-Agenten als zusätzliche Regeln lesen. Kostenlos: YouTube-Suche (Kontingent) + Gemini-Gratisstufe."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
FILE = STATE / "analytics" / "vorbild.json"
QUERIES = {"de": ["Hacker erklärt #shorts", "Sicherheitslücke #shorts", "IT Sicherheit #shorts"],
           "en": ["cybersecurity explained #shorts", "hacker explains #shorts", "zero day #shorts"]}


def load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def rules_text() -> str:
    """Kurzfassung für die Skript-Prompts."""
    d = load()
    pats = d.get("patterns") or []
    if not pats:
        return ""
    return ("VORBILDER (was bei erfolgreichen Security-Shorts dieser Woche funktioniert – übernimm das Prinzip, "
            "nicht den Inhalt):\n" + "\n".join(f"- {p}" for p in pats[:8]))


def due() -> bool:
    d = load()
    last = d.get("time", "")
    return not last or last < (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()


def _search(lang: str, tok: str) -> list[dict]:
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = {}
    for q in QUERIES[lang]:
        p = {"part": "snippet", "q": q, "type": "video", "videoDuration": "short", "order": "viewCount",
             "publishedAfter": after, "relevanceLanguage": lang, "maxResults": 8}
        req = urllib.request.Request("https://www.googleapis.com/youtube/v3/search?" + urllib.parse.urlencode(p),
                                     headers={"Authorization": f"Bearer {tok}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            for it in json.loads(r.read()).get("items", []):
                found[it["id"]["videoId"]] = it["snippet"]["title"]
    if not found:
        return []
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/videos?" + urllib.parse.urlencode(
        {"part": "statistics", "id": ",".join(list(found)[:50])}), headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        stats = {v["id"]: int(v["statistics"].get("viewCount", 0)) for v in json.loads(r.read()).get("items", [])}
    return sorted([{"id": k, "title": t, "views": stats.get(k, 0), "lang": lang} for k, t in found.items()],
                  key=lambda x: -x["views"])


def _analyze(video: dict) -> dict:
    """Gemini schaut das Video direkt über die YouTube-URL an."""
    import requests
    from . import llm
    prompt = ("Analysiere diesen YouTube-Short sekundengenau: Was passiert in den ersten 3 Sekunden (Bild, Text, "
              "erster Satz)? Wie ist der Spannungsbogen, wann kommt die Auflösung, wie endet er? Welche Bildsprache, "
              "Schnittfrequenz, Texteinblendungen, Stimme? Warum bleiben Zuschauer dran? Antworte als JSON: "
              '{"hook": "...", "struktur": "...", "bild": "...", "warum_es_wirkt": "...", "uebertragbar": ["3 Regeln"]}')
    body = {"contents": [{"role": "user", "parts": [
        {"file_data": {"file_uri": f"https://www.youtube.com/watch?v={video['id']}"}}, {"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}
    for model in llm.candidate_models()[:3]:
        r = requests.post(f"{llm.API}/models/{model}:generateContent", headers=llm._headers(), json=body, timeout=180)
        if r.status_code == 200:
            return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    raise RuntimeError(f"Videoanalyse fehlgeschlagen: HTTP {r.status_code}")


def run(log=print) -> None:
    if not os.environ.get("YOUTUBE_CLIENT_JSON") or not due():
        return
    from . import llm, youtube
    try:
        tok = youtube.access_token("de")
        top = (_search("de", tok)[:2] + _search("en", tok)[:2])
    except Exception as e:  # noqa: BLE001
        log(f"Vorbild-Agent: Suche fehlgeschlagen: {str(e)[:120]}")
        return
    analyses = []
    for v in top:
        try:
            analyses.append({**v, "analyse": _analyze(v)})
        except Exception as e:  # noqa: BLE001
            log(f"Vorbild-Agent: {v['title'][:40]}: {str(e)[:100]}")
    if not analyses:
        return
    try:
        res, _ = llm.generate_json(
            "Leite aus diesen Analysen erfolgreicher Security-Shorts 5–8 konkrete, übertragbare Regeln für unseren "
            "Kanal ab (Hook, Aufbau, Bild, Tempo, Schluss). Jede Regel max. 20 Wörter, keine Inhalte kopieren. "
            f'Antworte als JSON {{"patterns": ["..."]}}. ANALYSEN: {json.dumps(analyses, ensure_ascii=False)[:12000]}')
        pats = res.get("patterns") or []
    except Exception as e:  # noqa: BLE001
        log(f"Vorbild-Agent: Auswertung fehlgeschlagen: {str(e)[:100]}")
        return
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "patterns": pats,
                                "videos": [{k: a[k] for k in ("id", "title", "views", "lang")} for a in analyses]},
                               ensure_ascii=False, indent=2))
    log(f"Vorbild-Agent: {len(analyses)} Vorbilder analysiert, {len(pats)} Regeln abgeleitet")
