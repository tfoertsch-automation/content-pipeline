"""Upload-Plan: eine Übersicht, wann welches Video auf welche Plattform kommt.
Aktualisiert sich selbst (angeheftete Telegram-Nachricht wird bei jedem Lauf neu berechnet) und kommt per /plan.

Täglich (Europe/Berlin):
  07:30 ▶️ YouTube   Bug des Tages (neu)
  08:00 📸 Instagram ein älteres Video aus der Warteschlange (schon auf YouTube, noch nicht auf Instagram)
  12:00 📸 Instagram Bug des Tages (neu)
  16:00 ▶️ YouTube   Erklärvideo (neu)
  18:00 📸 Instagram Erklärvideo (neu)
Erledigt: YouTube automatisch per Kanal-Abgleich, Instagram per Antippen von /ig_MMTTx (oder /yt_MMTTx)."""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import telegram

BERLIN = ZoneInfo("Europe/Berlin")
STATE = Path("state")
FILE = STATE / "uploads.json"
SLOTS = [("07:30", "yt", "threat"), ("08:00", "ig", "backlog"), ("12:00", "ig", "threat"),
         ("16:00", "yt", "explain"), ("18:00", "ig", "explain")]
NAME = {"threat": "Bug des Tages", "explain": "Erklärvideo"}
ICON = {"yt": "▶️ YouTube", "ig": "📸 Insta"}
DAYS_SHOWN = 4
WD = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def load() -> dict:
    try:
        d = json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        d = {}
    for k in ("ig_done", "yt_done", "tags"):
        d.setdefault(k, {})
    d.setdefault("backlog_order", [])
    return d


def save(d: dict) -> None:
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1))


def code(key: str) -> str:
    day, kind = key.split(":")
    return day[5:7] + day[8:10] + ("b" if kind == "threat" else "e")


def key_of(c: str) -> str | None:
    m = re.fullmatch(r"(\d\d)(\d\d)([be])", c.lower())
    if not m:
        return None
    year = datetime.now(BERLIN).year
    return f"{year}-{m.group(1)}-{m.group(2)}:{'threat' if m.group(3) == 'b' else 'explain'}"


def _archive() -> dict:
    try:
        return {v["key"]: v for v in json.loads((STATE / "archiv.json").read_text())["videos"]}
    except Exception:  # noqa: BLE001
        return {}


def _prod(day: str, kind: str) -> dict | None:
    p = STATE / day / ("production_explain.json" if kind == "explain" else "production.json")
    try:
        return json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return None


def _title(v: dict | None, prod: dict | None) -> str:
    t = (v or {}).get("title_de") or (((prod or {}).get("versions") or [{}])[-1]).get("title_de") or ""
    return t.split(" | ")[0]


def _yt_done(key: str, st: dict, arch: dict) -> bool:
    v = arch.get(key) or {}
    return bool(v.get("youtube_de") or st["yt_done"].get(key))


def _new_state(day: str, kind: str, arch: dict) -> tuple[str, str]:
    """(Status-Symbol, Titel) für ein neues Video eines Tages."""
    key = f"{day}:{kind}"
    prod = _prod(day, kind)
    if key in arch:
        return "📦", _title(arch[key], prod)
    if prod and prod.get("versions"):
        return "⏳", _title(None, prod) + " (wartet auf Freigabe)"
    ch = STATE / day / "choice.json"
    if ch.exists():
        c = json.loads(ch.read_text())
        if (kind == "threat" and c.get("skip")) or (kind == "explain" and not c.get("explainer")):
            return "–", "heute keins"
        return "⏳", _chosen_title(day, kind, c) or "gewähltes Thema (in Produktion)"
    return "🕒", "nach Themenwahl im Briefing"


def _chosen_title(day: str, kind: str, c: dict) -> str:
    """Titel des im Briefing gewählten Themas (gleich nach der Auswahl, noch vor dem ersten Storyboard)."""
    try:
        t = json.loads((STATE / day / "topics.json").read_text())
        if kind == "explain":
            ex = [e for e in t.get("explainers") or [] if str(e.get("letter", "")).upper() == str(c.get("explainer", "")).upper()]
            return (ex[0].get("title_de") or "") if ex else ""
        ranks = c.get("ranks") or []
        if ranks:
            tp = (t.get("topics") or [])[int(ranks[0]) - 1]
            return tp.get("title_de") or tp.get("title") or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def schedule(now: datetime | None = None) -> list[tuple[datetime, list[dict]]]:
    now = now or datetime.now(BERLIN)
    st, arch = load(), _archive()
    today = now.date()
    # Warteschlange: auf YouTube online, auf Instagram noch nicht, eigener Instagram-Termin schon vorbei
    order = {k: i for i, k in enumerate(st["backlog_order"])}
    queue = [k for k, v in arch.items() if not st["ig_done"].get(k) and v["day"] < today.isoformat()]
    queue.sort(key=lambda k: (order.get(k, 999), k))
    out = []
    for i in range(DAYS_SHOWN):
        day = today + timedelta(days=i)
        ds = day.isoformat()
        rows = []
        for hm, plat, kind in SLOTS:
            h, m = map(int, hm.split(":"))
            at = datetime(day.year, day.month, day.day, h, m, tzinfo=BERLIN)
            if kind == "backlog":
                if at < now - timedelta(hours=1) and i == 0:
                    continue  # heutiger Morgen-Termin verstrichen -> Warteschlange rückt morgen nach
                if not queue:
                    continue
                key = queue.pop(0)
                rows.append({"at": at, "plat": plat, "key": key, "sym": "📦", "label": "Älteres Video",
                             "title": _title(arch[key], None), "done": False})
                continue
            key = f"{ds}:{kind}"
            sym, title = _new_state(ds, kind, arch)
            if sym == "–":
                continue
            done = _yt_done(key, st, arch) if plat == "yt" else bool(st["ig_done"].get(key))
            rows.append({"at": at, "plat": plat, "key": key, "sym": sym, "label": NAME[kind], "title": title,
                         "done": done})
        out.append((datetime(day.year, day.month, day.day, tzinfo=BERLIN), rows))
    return out


def render(now: datetime | None = None) -> str:
    now = now or datetime.now(BERLIN)
    st = load()
    lines = ["📅 <b>Upload-Plan</b> – aktualisiert sich selbst", ""]
    for day, rows in schedule(now):
        lines.append(f"<b>{WD[day.weekday()]} {day.strftime('%d.%m.')}</b>" + ("  (heute)" if day.date() == now.date() else ""))
        if not rows:
            lines.append("   –")
        pend = [r for r in rows if r["sym"] == "🕒"]
        if len(pend) >= 2:  # Thema noch offen -> eine kompakte Zeile statt vier
            rows = [r for r in rows if r["sym"] != "🕒"] + [{"compact": True}]
        for r in rows:
            if r.get("compact"):
                lines.append("🕒 Neue Videos (nach Themenwahl): ▶️ 07:30 + 16:00 · 📸 12:00 + 18:00")
                continue
            c = code(r["key"])
            tag = st["tags"].get(r["key"]) or f"#V{c}"
            if r["done"]:
                state = "✅"
            elif r["sym"] == "📦":
                state = "⚠️ jetzt" if r["at"] <= now else "📦"
            else:
                state = r["sym"]
            ttl = html.escape(r["title"][:60])
            act = ""
            if not r["done"] and r["sym"] == "📦":
                act = f"\n      {tag}  /{r['plat']}_{c}"
            lines.append(f"{state} {r['at'].strftime('%H:%M')} {ICON[r['plat']]} · {r['label']}: {ttl}{act}")
        lines.append("")
    lines += ["📦 bereit · ⏳ in Arbeit · 🕒 Thema offen · ✅ hochgeladen",
              "#… antippen = Video &amp; Texte · /ig_… oder /yt_… antippen = als hochgeladen abhaken",
              "Beides auf einmal: /beide_MMTTb bzw. …e (z. B. /beide_1222b) – oder einfach „ig 1222b“ schreiben.",
              "YouTube wird auch automatisch erkannt (alle paar Stunden)."]
    return "\n".join(lines)


def _body_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def refresh(force_new: bool = False) -> None:
    """Angeheftete Plan-Nachricht aktualisieren (nur wenn sich etwas geändert hat)."""
    if not telegram.enabled():
        return
    st = load()
    text = render()
    h = _body_hash(re.sub(r"⚠️ jetzt|📦", "", text)) + _body_hash(text)[:6]
    if not force_new and st.get("pin_id") and st.get("hash") == h:
        return
    stamp = datetime.now(BERLIN).strftime("%d.%m. %H:%M")
    full = text + f"\n<i>Stand {stamp}</i>"
    if st.get("pin_id") and not force_new:
        try:
            telegram._call("editMessageText", {"chat_id": telegram.chat_id(), "message_id": st["pin_id"],
                                               "text": full, "parse_mode": "HTML", "disable_web_page_preview": "true"})
            st["hash"] = h
            save(st)
            return
        except Exception as e:  # noqa: BLE001
            if "not modified" in str(e):
                st["hash"] = h
                save(st)
                return
    mid = telegram.send(full)
    try:
        if st.get("pin_id"):
            telegram._call("unpinChatMessage", {"chat_id": telegram.chat_id(), "message_id": st["pin_id"]})
    except Exception:  # noqa: BLE001
        pass
    try:
        telegram._call("pinChatMessage", {"chat_id": telegram.chat_id(), "message_id": mid,
                                          "disable_notification": "true"})
    except Exception as e:  # noqa: BLE001
        print("Plan anheften:", e)
    st["pin_id"], st["hash"] = mid, h
    save(st)
    if st.get("commands_set") != 2:  # Version 2: mit /pause, /weiter, /nur_bug, /einstellungen
        try:
            cmds = [("plan", "Upload-Plan: wann was wohin"), ("status", "Fortschritt der Videos"),
                    ("statistik", "Aufrufe und Abos"), ("einstellungen", "Pause, nur Bug des Tages"),
                    ("pause", "Videos aussetzen, z. B. /pause 3"), ("weiter", "Pause beenden"),
                    ("nur_bug", "Heute ohne Erklärvideo"), ("hilfe", "Alle Befehle")]
            telegram._call("setMyCommands", {"commands": json.dumps([{"command": c, "description": d} for c, d in cmds])})
            st["commands_set"] = 2
            save(st)
        except Exception as e:  # noqa: BLE001
            print("Befehle setzen:", e)


def mark(plat: str, c: str, only_set: bool = False) -> str:
    key = key_of(c)
    if not key:
        return "Unbekannter Code."
    st = load()
    bucket = "ig_done" if plat == "ig" else "yt_done"
    if st[bucket].get(key) and not only_set:
        del st[bucket][key]
        msg = f"↩️ {ICON[plat]} für {c} wieder offen."
    else:
        st[bucket][key] = datetime.now(BERLIN).isoformat()
        msg = f"✅ {ICON[plat]} für {c} abgehakt."
    save(st)
    return msg


def tick() -> None:
    """Upload-Plan-Agent (läuft zu jeder Upload-Zeit und nach Mitternacht, angestoßen vom Relay):
    YouTube abgleichen, Plan neu rechnen, und an anstehende/überfällige Uploads erinnern – je Termin nur einmal."""
    try:
        from . import archiv
        archiv.sync_youtube(force=True)  # hochgeladene YouTube-Videos automatisch abhaken
    except Exception as e:  # noqa: BLE001
        print("Upload-Plan: YouTube-Abgleich:", e)
    now = datetime.now(BERLIN)
    st = load()
    sent = st.setdefault("reminded", {})
    due = []
    for day, rows in schedule(now):
        if day.date() != now.date():
            continue
        for r in rows:
            slot = f"{r['key']}|{r['plat']}|{r['at'].strftime('%H:%M')}"
            if r["done"] or r["sym"] != "📦" or slot in sent:
                continue
            if r["at"] - timedelta(minutes=10) <= now:  # in 10 Minuten fällig oder schon überfällig
                due.append(r)
                sent[slot] = now.isoformat()
    # Erinnerungen älter als 3 Tage vergessen
    cutoff = (now - timedelta(days=3)).isoformat()
    st["reminded"] = {k: v for k, v in sent.items() if v >= cutoff}
    save(st)
    if due and telegram.enabled():
        lines = ["⏰ <b>Jetzt hochladen</b>"]
        for r in due:
            c = code(r["key"])
            tag = st["tags"].get(r["key"]) or f"#V{c}"
            lines.append(f"• {r['at'].strftime('%H:%M')} {ICON[r['plat']]} · {html.escape(r['title'][:60])}\n"
                         f"   {tag} (Video &amp; Texte)  ·  danach /{r['plat']}_{c}")
        telegram.send("\n".join(lines))
    refresh()
