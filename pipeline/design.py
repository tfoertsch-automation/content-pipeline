"""Design-Studie: die erfolgreichsten Erklär-Shorts (Security/Tech, DE+EN) technisch zerlegen lassen –
Schnitt-Takt, Text- und Untertitel-Stil, Anteil echter Clips, Bewegung, Farben, Lesbarkeit – und daraus messbare
Design-Regeln für unseren Renderer ableiten. Ergebnis: state/analytics/design.json. Läuft monatlich (und auf Anstoß)."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import llm

STATE = Path(__file__).resolve().parent.parent / "state"
FILE = STATE / "analytics" / "design.json"
QUERIES = ["cybersecurity explained shorts", "how hackers shorts", "tech explained shorts", "scam explained shorts",
           "IT Sicherheit erklärt shorts", "Betrugsmasche shorts", "Technik erklärt shorts", "Hacker shorts deutsch"]

ASK = """Analysiere diesen YouTube-Short als Video-Designer, Sekunde für Sekunde (Inhalt egal, nur Gestaltung).
Antworte als JSON mit Zahlen wo möglich:
{"dauer_s": 0, "schnitte_pro_10s": 0, "erstes_bild": "was ist in Sekunde 0 zu sehen (Text? Gesicht? Clip?)",
 "text_oben": {"vorhanden": true, "woerter": 0, "position": "oben/mitte", "groesse": "klein/mittel/gross", "stil": "..."},
 "untertitel": {"vorhanden": true, "woerter_gleichzeitig": 0, "position_prozent_von_oben": 0, "stil": "z. B. Wort für Wort, Hervorhebung, Farbe, Kasten"},
 "anteil_echte_clips_prozent": 0, "anteil_animation_grafik_prozent": 0, "anteil_sprecher_im_bild_prozent": 0,
 "bewegung": "ruhig/mittel/hektisch", "zooms_und_effekte": "...", "uebergaenge": "...",
 "farben": "...", "lesbarkeit": "wie wird Text auf Clips lesbar gehalten (Abdunklung, Kasten, Kontur …)",
 "ton": "Musik/Soundeffekte/nur Stimme", "ende": "wie endet das Video (Schleife, Frage, Abspann)",
 "was_wir_technisch_uebernehmen_sollten": ["3 konkrete, messbare Gestaltungsregeln"]}"""


def _yt(path: str, params: dict, tok: str) -> dict:
    req = urllib.request.Request(f"https://www.googleapis.com/youtube/v3/{path}?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def find(tok: str, n: int = 8) -> list[dict]:
    after = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = {}
    for q in QUERIES:
        for it in _yt("search", {"part": "snippet", "q": q, "type": "video", "videoDuration": "short",
                                 "order": "viewCount", "publishedAfter": after, "maxResults": 10}, tok).get("items", []):
            found[it["id"]["videoId"]] = {"title": it["snippet"]["title"], "channel": it["snippet"]["channelTitle"]}
    stats = {}
    ids = list(found)
    for i in range(0, len(ids), 50):
        for v in _yt("videos", {"part": "statistics,contentDetails", "id": ",".join(ids[i:i + 50])}, tok).get("items", []):
            stats[v["id"]] = int(v["statistics"].get("viewCount", 0))
    cands = sorted([{"id": k, **v, "views": stats.get(k, 0)} for k, v in found.items()], key=lambda x: -x["views"])[:40]
    # nur echte Erklär-/Security-/Tech-Shorts (keine Spiele, Musik, fremde Sprachen außer DE/EN)
    res, _ = llm.generate_json(
        "Welche dieser YouTube-Shorts sind Erklär- oder Aufklärungsvideos zu IT-Sicherheit, Betrug, Hacking oder Technik "
        "auf Deutsch oder Englisch? Keine Spiele, Musik, Comedy ohne Lerninhalt, keine anderen Sprachen. "
        f'JSON {{"ids": ["..."]}}. LISTE: {json.dumps([{k: c[k] for k in ("id", "title", "channel")} for c in cands], ensure_ascii=False)}')
    keep = set(res.get("ids") or [])
    return [c for c in cands if c["id"] in keep][:n]


def _analyze(vid: str) -> dict:
    import requests
    body = {"contents": [{"role": "user", "parts": [
        {"file_data": {"file_uri": f"https://www.youtube.com/watch?v={vid}"}}, {"text": ASK}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    last = ""
    for model in llm.candidate_models()[:3]:
        r = requests.post(f"{llm.API}/models/{model}:generateContent", headers=llm._headers(), json=body, timeout=240)
        if r.status_code == 200:
            return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        last = str(r.status_code)
    raise RuntimeError(f"HTTP {last}")


def run(log=print) -> dict:
    from . import youtube
    tok = youtube.access_token("de")
    vids = find(tok)
    out = []
    for v in vids:
        try:
            out.append({**v, "analyse": _analyze(v["id"])})
            log(f"Design: {v['views']:>9} Aufrufe · {v['title'][:60]}")
        except Exception as e:  # noqa: BLE001
            log(f"Design: {v['title'][:40]}: {str(e)[:80]}")
    res, _ = llm.generate_json(
        "Du bist Motion-Designer. Leite aus diesen Analysen der erfolgreichsten Erklär-Shorts konkrete, MESSBARE "
        "Gestaltungsregeln für einen Kanal mit animiertem Maskottchen, Texteinblendungen, Wort-Untertiteln und "
        "gelegentlichen Stock-Clips ab. Gib Zahlenwerte (Mittelwert und Spanne) wo möglich. JSON: "
        '{"werte": {"schnitte_pro_10s": "...", "anteil_echte_clips_prozent": "...", "untertitel_woerter_gleichzeitig": "...",'
        ' "untertitel_position_prozent": "...", "text_oben_woerter": "..."}, "regeln": ["8–12 Regeln, je max. 25 Wörter"],'
        ' "lesbarkeit": ["Techniken"], "nicht_uebertreiben": ["was zu viel wirkt"]}. '
        f"ANALYSEN: {json.dumps(out, ensure_ascii=False)[:30000]}")
    FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {"time": datetime.now(timezone.utc).isoformat(), "videos": out, **res}
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return data


def rules_text() -> str:
    try:
        d = json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        return ""
    # Was der Renderer selbst umsetzt (Zoom, Geräusche, Untertitel, Farben, Takt) oder unserem festen Schluss
    # widerspricht (Loop-Ende), geht nicht an die Skript-Agenten
    skip = ("loop", "beenden", "sfx", "zoom", "untertitel", "farb", "schnitte", "whoosh")
    r = [x for x in (d.get("regeln") or []) if not any(k in x.lower() for k in skip)]
    return ("DESIGN-REGELN (aus den erfolgreichsten Erklär-Shorts abgeleitet):\n" + "\n".join(f"- {x}" for x in r[:10])) if r else ""


if __name__ == "__main__":
    d = run()
    print(json.dumps({k: d.get(k) for k in ("werte", "regeln", "lesbarkeit", "nicht_uebertreiben")}, ensure_ascii=False, indent=1))
