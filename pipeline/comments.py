"""Kommentar-Agent: liest täglich neue YouTube-Kommentare beider Kanäle (nur lesend),
sortiert sie (Themenwunsch / Frage / Lob / Spam), schickt neue samt Antwortvorschlag nach Telegram
und gibt Themenwünsche als eigene Erklärvideo-Option ins Briefing („💬 von Zuschauern gewünscht“).
Instagram-Wünsche per Telegram: /wunsch <Thema>."""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path

from . import llm, telegram

FILE = Path("state/comments.json")


def load() -> dict:
    try:
        d = json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        d = {}
    d.setdefault("seen", [])
    d.setdefault("wishes", [])
    return d


def save(d: dict) -> None:
    d["seen"] = d["seen"][-2000:]
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1))


def add_wish(topic: str, source: str, d: dict | None = None) -> dict:
    d = d or load()
    t = topic.strip()[:120]
    for w in d["wishes"]:
        if w["topic"].lower() == t.lower() and not w.get("done"):
            w["count"] = w.get("count", 1) + 1
            return d
    d["wishes"].append({"topic": t, "count": 1, "source": source, "since": datetime.now(timezone.utc).date().isoformat()})
    return d


CHANNELS = {"de": "UCq4-81AAxL3RCBTgc3NYc3w", "en": "UCYV5pFcosNtQnxupYAIAO7A"}


def _fetch(lang: str) -> list[dict]:
    """Öffentliche Kommentare per API-Schlüssel (YOUTUBE_API_KEY) – die Kanal-Anmeldung darf Kommentare nicht lesen."""
    import os
    import urllib.parse
    import urllib.request
    key = os.environ.get("YOUTUBE_API_KEY", "")
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY fehlt")
    cid = CHANNELS[lang]
    url = "https://www.googleapis.com/youtube/v3/commentThreads?" + urllib.parse.urlencode(
        {"part": "snippet", "allThreadsRelatedToChannelId": cid, "maxResults": 50, "order": "time"})
    req = urllib.request.Request(url, headers={"x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    out = []
    for it in data.get("items", []):
        top = it["snippet"]["topLevelComment"]["snippet"]
        if top.get("authorChannelId", {}).get("value") == cid:
            continue  # eigene Kommentare (z. B. angeheftete Frage) überspringen
        out.append({"id": it["id"], "lang": lang, "video": it["snippet"].get("videoId", ""),
                    "author": top.get("authorDisplayName", ""), "text": top.get("textOriginal", "")[:600]})
    return out


def _classify(items: list[dict]) -> list[dict]:
    prompt = f"""Du betreust die YouTube-Kanäle "Bitey" (kurze Security-Videos für Laien, DE und EN).
Ordne jeden Kommentar ein und schreib, falls sinnvoll, eine kurze, freundliche Antwort in der Sprache des Kommentars
(max. 2 Sätze, per Du, kein Verkauf, bei Fragen eine konkrete hilfreiche Antwort; keine Antwort auf Spam).
Kommentare: {json.dumps([{k: c[k] for k in ("id", "text")} for c in items], ensure_ascii=False)}
JSON: {{"items": [{{"id": "...", "type": "wunsch|frage|lob|sonstiges|spam", "topic": "Themenwunsch als kurzer deutscher
Videotitel (nur bei wunsch, auch wenn eine Frage ein Thema für ein ganzes Video wäre)", "reply": "..."}}]}}"""
    d, _ = llm.generate_json(prompt)
    got = {x.get("id"): x for x in (d.get("items") if isinstance(d, dict) else d) or []}
    return [{**c, **{k: got.get(c["id"], {}).get(k, "") for k in ("type", "topic", "reply")}} for c in items]


def collect(notify: bool = True) -> list[dict]:
    """Neue Kommentare holen, einordnen, melden. Nie fatal."""
    d = load()
    new = []
    for lang in ("de", "en"):
        try:
            new += [c for c in _fetch(lang) if c["id"] not in d["seen"]]
        except Exception as e:  # noqa: BLE001
            body = ""
            try:
                body = json.loads(e.read().decode())["error"]["errors"][0].get("reason", "")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
            print(f"Kommentare {lang}: {str(e)[:120]} {body}")
    if not new:
        save(d)
        return []
    try:
        new = _classify(new)
    except Exception as e:  # noqa: BLE001
        print("Kommentare einordnen:", str(e)[:120])
    for c in new:
        d["seen"].append(c["id"])
        if c.get("type") == "wunsch" and c.get("topic"):
            add_wish(c["topic"], f"YouTube {c['lang'].upper()}", d)
    save(d)
    if notify and telegram.enabled():
        icon = {"wunsch": "💡", "frage": "❓", "lob": "💚", "spam": "🚫"}
        shown = [c for c in new if c.get("type") != "spam"]
        if shown:
            telegram.send(f"💬 <b>{len(shown)} neue{'r' if len(shown) == 1 else ''} Kommentar{'e' if len(shown) != 1 else ''}</b>"
                          " – Antwort kopieren und unter dem Video posten (Herz ❤️ geben hilft zusätzlich).")
        for c in shown:
            link = f"https://youtube.com/watch?v={c['video']}&lc={c['id']}" if c.get("video") else ""
            telegram.send(f"{icon.get(c.get('type'), '💬')} {'🇩🇪' if c['lang'] == 'de' else '🇬🇧'} "
                          f"<b>{html.escape(c['author'])}</b>: {html.escape(c['text'][:300])}"
                          + (f"\n💡 Themenwunsch: {html.escape(c['topic'])} → kommt ins Briefing" if c.get("topic") else "")
                          + (f"\n<a href=\"{link}\">Zum Kommentar</a>" if link else ""))
            if c.get("reply"):
                telegram.send(f"<code>{html.escape(c['reply'])}</code>")
    return new


def open_wishes() -> list[dict]:
    """Offene Wünsche; schon als Video umgesetzte (Titel im Archiv enthält das Thema) fallen raus."""
    try:
        from . import archiv
        made = [archiv._norm(v.get("title_de", "")) for v in json.loads(Path("state/archiv.json").read_text())["videos"]]
    except Exception:  # noqa: BLE001
        made = []
    def covered(w):
        t = archiv._norm(w["topic"]) if made else ""
        return bool(t) and any(t in m or m in t for m in made if m)
    return sorted([w for w in load()["wishes"] if not w.get("done") and not covered(w)], key=lambda w: -w.get("count", 1))


def mark_done(title: str) -> None:
    """Gewählter Wunsch: als erledigt markieren (wird nicht erneut angeboten)."""
    d = load()
    for w in d["wishes"]:
        if not w.get("done") and (w["topic"].lower() in title.lower() or title.lower() in w["topic"].lower()):
            w["done"] = datetime.now(timezone.utc).date().isoformat()
    save(d)
