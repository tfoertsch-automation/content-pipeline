"""Nachfrage-Agent: Themen nach echtem Zuschauer-Interesse bewerten + „Teil 2“ bei eigenen Erfolgen.

Idee aus Creator-Videos (25.12.): „Ausreißer“ – Videos, die weit mehr Aufrufe haben, als ihr Kanal Abonnenten hat –
zeigen, dass die Leute das THEMA wollten, nicht den Kanal. Bisher wählte Bitey Themen nur nach Wichtigkeit der Lücke.

1. demand(topic): sucht die meistgesehenen Videos der letzten 30 Tage zum Thema (YouTube Data API, öffentlicher
   Schlüssel) und berechnet
     • views_top: Aufrufe des stärksten Videos,
     • outlier: bestes Verhältnis Aufrufe / Abonnenten des Kanals (≥ 3 = Ausreißer),
     • demand_score 0–100 (fließt in den Gesamtscore der Themenwahl ein).
2. teil2(): prüft die eigenen hochgeladenen Videos (≥ 48 h alt); läuft eines ≥ 2,5× besser als der Median der
   eigenen Videos, kommt ein „Teil 2“-Vorschlag ins Briefing.
Kontingent: pro Thema 1 Suche (100 Einheiten) + 2 Listenabfragen (2 Einheiten); max. 12 Themen am Tag.
"""
from __future__ import annotations

import json
import math
import re
import os
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
API = "https://www.googleapis.com/youtube/v3/"
MAX_TOPICS = 12
_CACHE: dict[str, dict] = {}


def _get(endpoint: str, **params) -> dict:
    params["key"] = os.environ.get("YOUTUBE_API_KEY", "")
    with urllib.request.urlopen(API + endpoint + "?" + urllib.parse.urlencode(params), timeout=20) as r:
        return json.loads(r.read())


_FILLER = re.compile(r"(?i)\b(jetzt|sofort|schock|notfall|riesen|achtung|gefahr|im visier|entdeckt|gehackt|"
                     r"kritisch\w*|gefährden|kompromittiert|so|deine?n?|dein|ihr|der|die|das|und|in|für|von|mit)\b")


def _query(topic: dict) -> str:
    """Suchbegriffe wie ein Zuschauer: yt_query der Themenwahl, sonst Kurzform der Schlagzeile (vor dem Doppelpunkt)."""
    q = topic.get("yt_query") or topic.get("product") or ""
    if not q:
        title = str(topic.get("title_de") or topic.get("title") or "")
        head, _, tail = title.partition(":")
        q = head if len(head.split()) >= 2 else f"{head} {tail}"
        q = re.sub(r"(\w)-(?=\s|$)", r"\1", _FILLER.sub(" ", q))
        q = re.sub(r"\s+", " ", q).strip(" -–:")
    return str(q)[:60].strip()


def demand(topic: dict, region: str = "DE", lang: str = "de") -> dict:
    q = _query(topic)
    if not q or not os.environ.get("YOUTUBE_API_KEY"):
        return {}
    if q in _CACHE:
        return _CACHE[q]
    after = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        ids = [it["id"]["videoId"] for it in _get("search", part="snippet", q=q, type="video", order="viewCount",
                                                      publishedAfter=after, maxResults=8, regionCode=region,
                                                      relevanceLanguage=lang).get("items", [])]
        if not ids and len(q.split()) > 2:  # zu speziell → mit den ersten zwei Begriffen nochmal
            ids = [it["id"]["videoId"] for it in _get("search", part="snippet", q=" ".join(q.split()[:2]), type="video",
                                                          order="viewCount", publishedAfter=after, maxResults=8,
                                                          regionCode=region, relevanceLanguage=lang).get("items", [])]
        if not ids:  # keine Treffer = unbekannt (neutral), nicht „keine Nachfrage“
            _CACHE[q] = res = {"query": q, "error": "keine Treffer"}
            return res
        vids = _get("videos", part="statistics,snippet", id=",".join(ids)).get("items", [])
        chans = {c["id"]: int(c["statistics"].get("subscriberCount") or 0)
                 for c in _get("channels", part="statistics",
                               id=",".join({v["snippet"]["channelId"] for v in vids})).get("items", [])}
        rows = []
        for v in vids:
            t = v["snippet"]["title"]
            al = (v["snippet"].get("defaultAudioLanguage") or v["snippet"].get("defaultLanguage") or "")[:2]
            if (al and al not in ("de", "en")) or any(ord(ch) > 0x17F for ch in t if ch.isalpha()) \
                    or any(ch in t for ch in "ăắằơưđũĩạảấầậẩẫểễệềếọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"):
                continue  # nur deutsch-/englischsprachige Videos zählen (Probelauf: vietnamesische Treffer)
            views = int(v["statistics"].get("viewCount") or 0)
            subs = chans.get(v["snippet"]["channelId"], 0)
            rows.append({"title": v["snippet"]["title"][:90], "channel": v["snippet"]["channelTitle"][:40],
                         "views": views, "subs": subs, "ratio": round(views / max(subs, 500), 1),
                         "url": f"https://youtu.be/{v['id']}"})
        rows.sort(key=lambda r: -r["views"])
        top = rows[0]["views"] if rows else 0
        outlier = max((r["ratio"] for r in rows), default=0.0)
        # 0–100: Reichweite (log) + Ausreißer-Bonus
        reach = min(1.0, math.log10(max(top, 1)) / 6)  # 1 Mio. Aufrufe = voll
        bonus = min(1.0, outlier / 10)
        score = round(100 * (0.65 * reach + 0.35 * bonus))
        res = {"query": q, "views_top": top, "outlier": outlier, "demand_score": score,
               "examples": sorted(rows, key=lambda r: -r["ratio"])[:3]}
    except Exception as e:  # noqa: BLE001
        res = {"query": q, "error": str(e)[:100]}
    _CACHE[q] = res
    return res


def annotate(topics: list[dict], log=print) -> None:
    """Hängt demand an die Themen-Kandidaten (wird im Gesamtscore gewichtet)."""
    for t in topics[:MAX_TOPICS]:
        d = demand(t)
        if d and "demand_score" in d:
            t["demand"] = d
            t["demand_score"] = d["demand_score"]
    n = sum(1 for t in topics if t.get("demand_score") is not None)
    if n:
        log(f"Nachfrage-Agent: {n} Themen bewertet")


def label(t: dict) -> str:
    d = t.get("demand") or {}
    if not d.get("demand_score"):
        return ""
    s = f"Nachfrage {d['demand_score']}/100 (Top-Video {d['views_top']:,} Aufrufe".replace(",", ".")
    if d.get("outlier", 0) >= 3:
        s += f", Ausreißer ×{d['outlier']:.0f} 🔥"
    return s + ")"


def teil2(log=print) -> list[dict]:
    """Eigene Videos, die deutlich besser laufen als der Rest → Vorschlag für eine Fortsetzung."""
    key = os.environ.get("YOUTUBE_API_KEY")
    from . import archiv
    vids = []
    for e in archiv.load()["videos"]:
        for lang in ("de", "en"):
            yt = e.get(f"youtube_{lang}") or {}
            if yt.get("id"):
                vids.append({"key": e["key"], "lang": lang, "id": yt["id"], "title": e.get(f"title_{lang}", ""),
                             "day": e.get("day", "")})
    if not key or len(vids) < 5:
        return []
    stats = {}
    for i in range(0, len(vids), 50):
        try:
            for v in _get("videos", part="statistics,snippet", id=",".join(x["id"] for x in vids[i:i + 50])).get("items", []):
                pub = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
                stats[v["id"]] = (int(v["statistics"].get("viewCount") or 0), pub)
        except Exception as e:  # noqa: BLE001
            log(f"Teil-2-Check: {str(e)[:80]}")
            return []
    out = []
    for lang in ("de", "en"):
        rows = [(x, *stats[x["id"]]) for x in vids if x["lang"] == lang and x["id"] in stats
                and datetime.now(timezone.utc) - stats[x["id"]][1] > timedelta(hours=48)]
        if len(rows) < 5:
            continue
        med = statistics.median(r[1] for r in rows) or 1
        for x, views, pub in rows:
            if views >= 2.5 * med and views >= 300 and datetime.now(timezone.utc) - pub < timedelta(days=21):
                out.append({**x, "views": views, "median": int(med), "factor": round(views / med, 1)})
    out.sort(key=lambda r: -r["factor"])
    done = _done()
    out = [r for r in out if r["id"] not in done][:2]
    if out:
        log("Teil-2-Kandidaten: " + ", ".join(f"{r['title'][:30]} ×{r['factor']}" for r in out))
    return out


def _done() -> set:
    try:
        return set(json.loads((STATE / "teil2_done.json").read_text()))
    except Exception:  # noqa: BLE001
        return set()


def mark_done(yid: str) -> None:
    d = _done() | {yid}
    (STATE / "teil2_done.json").write_text(json.dumps(sorted(d)))
