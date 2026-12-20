"""Archiv-Agent: führt ein dauerhaftes Verzeichnis aller fertigen und veröffentlichten Videos (state/archiv.json)
und verhindert doppelte Videos und Inhalte.

- Jede Übergabe (freigegebenes Video) wird eingetragen: Tag, Format, Titel DE/EN, Thema, CVEs, Produkt, Release.
- Abgleich mit YouTube (höchstens alle 6 h): Welche Videos sind wirklich online? -> Video-ID und Datum.
- Prüft vor jeder Produktion, ob Thema/CVEs schon veröffentlicht wurden, und blockiert Duplikate.
- Speichern wird nach dem Schreiben gelesen und geprüft (atomar über temporäre Datei)."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
FILE = STATE / "archiv.json"


def load() -> dict:
    try:
        d = json.loads(FILE.read_text())
        if isinstance(d, dict) and isinstance(d.get("videos"), list):
            return d
    except Exception:  # noqa: BLE001
        pass
    return {"videos": [], "youtube_sync": ""}


def save(d: dict) -> None:
    """Atomar schreiben und danach prüfen – ein kaputtes Archiv darf nie entstehen."""
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    json.loads(tmp.read_text())  # wirft, falls ungültig
    tmp.replace(FILE)
    if len(load()["videos"]) != len(d["videos"]):
        raise RuntimeError("Archiv konnte nicht korrekt gespeichert werden")


def _key(day: str, kind: str) -> str:
    return f"{day}:{kind}"


def _norm(t: str) -> str:
    t = t.split(" | ")[0].lower()
    return re.sub(r"[^a-z0-9äöüß]+", " ", t).strip()


def record(day: str, kind: str, version: int, script: dict, topic: dict, release: str = "") -> None:
    """Freigegebenes und übergebenes Video eintragen (idempotent)."""
    d = load()
    de, en = script.get("de") or {}, script.get("en") or {}
    entry = {"key": _key(day, kind), "day": day, "kind": kind, "version": version,
             "title_de": de.get("title", ""), "title_en": en.get("title", ""),
             "topic_title": topic.get("title_de", ""), "topic_id": topic.get("id", ""),
             "cves": sorted(set(topic.get("cves") or [])), "release": release,
             "handed_over": datetime.now(timezone.utc).isoformat()}
    old = next((v for v in d["videos"] if v["key"] == entry["key"]), None)
    if old:
        old.update({k: v for k, v in entry.items() if v})
    else:
        d["videos"].append(entry)
    save(d)


def covered(days: int = 30) -> tuple[set, list[str], set]:
    """(CVEs, Titel, Erklär-Themen-IDs) der letzten Tage – fertig übergeben oder auf YouTube online."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    cves, titles, ids = set(), [], set()
    for v in load()["videos"]:
        if v.get("day", "") >= since:
            cves |= set(v.get("cves") or [])
            titles.append(v.get("topic_title") or v.get("title_de", ""))
            if v.get("kind") == "explain" and v.get("topic_id"):
                ids.add(v["topic_id"])
    return cves, [t for t in titles if t], ids


def duplicate_of(kind: str, topic: dict, day: str) -> dict | None:
    """Gibt es zu diesem Thema schon ein veröffentlichtes/übergebenes Video (an einem anderen Tag)?"""
    cves = set(topic.get("cves") or [])
    title = _norm(topic.get("title_de", ""))
    for v in load()["videos"]:
        if v.get("day") == day and v.get("kind") == kind:
            continue  # dasselbe Video in neuer Version ist kein Duplikat
        if kind == "threat" and cves and cves & set(v.get("cves") or []):
            return v
        if kind == "explain" and v.get("kind") == "explain" and (
                (topic.get("id") and topic.get("id") == v.get("topic_id")) or
                (title and title == _norm(v.get("topic_title", "")))):
            return v
    return None


def sync_youtube(force: bool = False) -> None:
    """Abgleich mit den Kanälen: welche archivierten Videos sind online (Titelvergleich), welche fehlen."""
    if not os.environ.get("YOUTUBE_CLIENT_JSON"):
        return
    d = load()
    if not force and d.get("youtube_sync", "") > (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat():
        return
    from . import stats
    online = {}
    for lang in ("de", "en"):
        try:
            for v in stats.channel_stats(lang)["videos"]:
                online[(lang, _norm(v["title"]))] = v
        except Exception as e:  # noqa: BLE001
            print(f"Archiv: YouTube-Abgleich {lang} fehlgeschlagen: {str(e)[:100]}")
            return
    for v in d["videos"]:
        for lang in ("de", "en"):
            hit = online.get((lang, _norm(v.get(f"title_{lang}", ""))))
            if hit:
                v[f"youtube_{lang}"] = {"id": hit["id"], "published": hit["published"], "views": hit["views"]}
    d["youtube_sync"] = datetime.now(timezone.utc).isoformat()
    save(d)


def backfill_from_state() -> int:
    """Einmalig: alle bisher übergebenen Videos aus den Tagesordnern ins Archiv übernehmen."""
    n = 0
    for dx in sorted(STATE.glob("2026-*")):
        tf = dx / "topics.json"
        if not tf.exists():
            continue
        tp = json.loads(tf.read_text())
        ch = json.loads((dx / "choice.json").read_text()) if (dx / "choice.json").exists() else {}
        for kind, pf, sp in (("threat", "production.json", "script_v{}.json"),
                             ("explain", "production_explain.json", "explain_script_v{}.json")):
            p = dx / pf
            if not p.exists():
                continue
            pr = json.loads(p.read_text())
            v = pr["versions"][-1] if pr["versions"] else {}
            if pr.get("status") != "approved" or not (dx / sp.format(v.get("version"))).exists():
                continue
            if kind == "threat":
                topic = next((t for t in tp.get("topics", []) if t.get("rank") in ch.get("ranks", [])), {})
            else:
                topic = next((o for o in tp.get("explainers", []) if o.get("letter") == ch.get("explainer")), {})
            record(dx.name, kind, v["version"], json.loads((dx / sp.format(v["version"])).read_text()), topic,
                   v.get("release", ""))
            n += 1
    return n
