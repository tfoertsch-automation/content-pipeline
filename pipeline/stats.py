"""Statistik-Abruf beider Kanäle (nur lesen): Aufrufe, Likes, Kommentare, Abos und – soweit YouTube sie schon
liefert (1–3 Tage Verzögerung) – Wiedergabedauer und Anteil gesehen. Ergebnis: state/analytics/stats_<Datum>.json."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import youtube

STATE = Path(__file__).resolve().parent.parent / "state"
API = "https://www.googleapis.com/youtube/v3"
YTA = "https://youtubeanalytics.googleapis.com/v2/reports"


def _get(url: str, params: dict, tok: str) -> dict:
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def channel_stats(lang: str) -> dict:
    tok = youtube.access_token(lang)
    ch = _get(f"{API}/channels", {"part": "snippet,statistics,contentDetails", "mine": "true"}, tok)["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, page = [], None
    while True:
        p = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50, **({"pageToken": page} if page else {})}
        d = _get(f"{API}/playlistItems", p, tok)
        ids += [i["contentDetails"]["videoId"] for i in d.get("items", [])]
        page = d.get("nextPageToken")
        if not page:
            break
    videos = []
    for i in range(0, len(ids), 50):
        d = _get(f"{API}/videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50])}, tok)
        for v in d.get("items", []):
            st = v.get("statistics", {})
            videos.append({"id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"],
                           "duration": v["contentDetails"]["duration"], "views": int(st.get("viewCount", 0)),
                           "likes": int(st.get("likeCount", 0)), "comments": int(st.get("commentCount", 0))})
    an = {}
    try:  # Analytics je Video (kommt bei neuen Videos oft erst nach 1–3 Tagen)
        start = min((v["published"][:10] for v in videos), default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        r = _get(YTA, {"ids": "channel==MINE", "startDate": start,
                       "endDate": (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d"),
                       "metrics": "views,averageViewDuration,averageViewPercentage,subscribersGained,shares",
                       "dimensions": "video", "sort": "-views", "maxResults": 200}, tok)
        cols = [c["name"] for c in r.get("columnHeaders", [])]
        for row in r.get("rows", []) or []:
            an[row[0]] = dict(zip(cols, row))
    except Exception as e:  # noqa: BLE001
        an = {"_error": str(e)[:200]}
    for v in videos:
        a = an.get(v["id"]) if isinstance(an, dict) else None
        if a:
            v.update(avg_view_s=a.get("averageViewDuration"), avg_view_pct=a.get("averageViewPercentage"),
                     subs_gained=a.get("subscribersGained"), shares=a.get("shares"))
    s = ch["statistics"]
    return {"channel": ch["snippet"]["title"], "handle": ch["snippet"].get("customUrl", ""),
            "channel_id": ch["id"], "subscribers": int(s.get("subscriberCount", 0)),
            "views": int(s.get("viewCount", 0)), "videos": videos, "analytics_note": an.get("_error") if isinstance(an, dict) else None}


def summary(out: dict) -> str:
    import html
    lines = ["📈 <b>Kanal-Statistik</b>"]
    for lang, flag in (("de", "🇩🇪"), ("en", "🇬🇧")):
        c = out.get(lang) or {}
        vids = c.get("videos") or []
        if not vids:
            lines.append(f"{flag} {c.get('error', 'keine Videos')[:80]}")
            continue
        tot = sum(v["views"] for v in vids)
        ret = [v["avg_view_pct"] for v in vids if v.get("avg_view_pct") is not None]
        lines.append(f"\n{flag} <b>{html.escape(c['channel'])}</b>: {c['subscribers']} Abos · {tot} Aufrufe · "
                     f"Ø {tot / len(vids):.0f}/Video" + (f" · Ø {sum(ret) / len(ret):.0f} % gesehen" if ret else ""))
        for v in sorted(vids, key=lambda v: -v["views"])[:3]:
            extra = f" · {v['avg_view_pct']:.0f} % gesehen" if v.get("avg_view_pct") is not None else ""
            lines.append(f"• {v['views']} – {html.escape(v['title'].split(' | ')[0][:50])}{extra}")
    if not any(v.get("avg_view_pct") is not None for l in ("de", "en") for v in (out.get(l) or {}).get("videos", [])):
        lines.append("\n<i>Wiedergabedauer liefert YouTube erst nach 1–3 Tagen.</i>")
    return "\n".join(lines)


def main() -> int:
    out = {"time": datetime.now(timezone.utc).isoformat()}
    for lang in ("de", "en"):
        try:
            out[lang] = channel_stats(lang)
        except Exception as e:  # noqa: BLE001
            out[lang] = {"error": str(e)[:300]}
    d = STATE / "analytics"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"stats_{datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M')}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2))
    try:
        from . import telegram
        if telegram.enabled():
            telegram.send(summary(out))
    except Exception as e:  # noqa: BLE001
        print("Telegram:", e)
    print(json.dumps({k: (v.get("channel"), v.get("subscribers"), len(v.get("videos", []))) if isinstance(v, dict) else v
                      for k, v in out.items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
