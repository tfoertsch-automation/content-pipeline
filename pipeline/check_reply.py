"""Liest deine Antworten: Themenwahl (Briefing) und Freigabe/Änderung (Video)."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import mailer, notify, telegram

BERLIN = ZoneInfo("Europe/Berlin")
STATE = Path(__file__).resolve().parent.parent / "state"
QUOTE_START = re.compile(r"^(>|-{2,}|Am .+ schrieb|On .+ wrote|Von:|From:|Gesendet:|Sent:|"
                         r"(mit )?(freundlichen|besten|viele|liebe|lg|vg|mfg)\b.*gr(ü|ue)(ß|ss)|gru(ß|ss)\b|"
                         r"cheers|best regards|von meinem)", re.I)
APPROVE = re.compile(r"^(ok(ay)?|passt|freigabe|freigegeben|go|ja|yes|top|perfekt|läuft|lgtm|👍)\b", re.I)
APPROVE_ANY = re.compile(r"\b(freigegeben|freigabe|approved)\b|👍", re.I)
CHANGE_HINT = re.compile(r"\b(aber|bitte|änder\w*|noch|statt|nicht|kürz\w*|länger|besser|ergänz\w*|weg|raus|"
                         r"nenn\w*|sprich\w*|aussprech\w*|füg\w*|mach\w*|neu\w*)\b", re.I)


def classify(text: str) -> str:
    """approve = nur Freigabe; approve_after = Änderung umsetzen und danach ohne weitere Rückfrage freigeben;
    feedback = Änderungswunsch."""
    t = text.strip()
    if t.startswith(("👍", "✅")) and len(t) < 20:
        return "approve"
    if APPROVE.match(t) and len(t) < 60 and not CHANGE_HINT.search(t):
        return "approve"
    if APPROVE_ANY.search(t) and CHANGE_HINT.search(t):
        return "approve_after"
    if APPROVE.match(t) and len(t) < 60:
        return "feedback"  # „Ok, aber …“ = Änderungswunsch
    return "feedback"


def own_text(body: str) -> str:
    lines = []
    for line in body.splitlines():
        if QUOTE_START.match(line.strip()):
            break
        if line.strip():
            lines.append(line.strip())
    return " ".join(lines)[:1000]


LETTER = re.compile(r"(?:(?<=\d)|(?<=\s)|(?<=^)|(?<=[,;:+&]))([a-eA-E])(?=$|\s|[.,;:!)\-–])")


def default_letter() -> str:
    """Standard-Erklärvideo, wenn kein Buchstabe angegeben ist (Vorauswahl für einen Tag möglich)."""
    f = STATE / "explainer_default.json"
    if f.exists():
        d = json.loads(f.read_text())
        if d.get("date") == datetime.now(timezone.utc).astimezone(BERLIN).strftime("%Y-%m-%d"):
            return d.get("letter", "A")
    return "A"


def parse_choice(body: str, n_topics: int) -> dict | None:
    """'2' -> Thema 2 + Erklärvideo A; '2 B' -> + Erklärvideo B; '2 ohne' -> kein Erklärvideo; 'nix' -> nichts;
    'B' -> nur Erklärvideo B."""
    own = own_text(body)[:500]
    if not own:
        return None
    lm = LETTER.search(own)
    letter = lm.group(1).upper() if lm else None
    no_explain = re.search(r"\bohne\b|kein(e|en)?\s+erkl", own, re.I) is not None
    if re.match(r"^(nix|nichts|skip|kein|keins|none)\b", own, re.I) and not re.search(r"\d", own):
        return {"skip": True, "note": own, "explainer": letter}
    # Füllwörter am Anfang erlauben: "Thema 2", "Nr. 3", "Ich nehme 1", "Nummer 2 bitte"
    own2 = re.sub(r"^(ich\s+nehme|nimm|bitte|gerne|thema|themen|nr\.?|nummer|number|topic|#|\s)+", "", own, flags=re.I)
    m = re.match(r"^\s*([1-9])(?!\d)(?:\s*(?:,|\+|&|und|and)\s*([1-9])(?!\d))*", own2, re.I)
    if m:
        nums = [int(x) for x in re.findall(r"[1-9]", m.group(0)) if 1 <= int(x) <= n_topics]
        note = own2[m.end():]
    else:
        m = re.search(r"(?<!\d)([1-9])(?!\d)", own)
        nums = [int(m.group(1))] if m and 1 <= int(m.group(1)) <= n_topics else []
        note = own
    if letter:
        note = LETTER.sub(" ", note, count=1)
    note = re.sub(r"\bohne\b", "", note, flags=re.I).strip(" -–:,.")
    if not nums:
        if letter:
            return {"skip": True, "note": note, "explainer": letter}
        return None
    return {"skip": False, "ranks": nums, "note": note,
            "explainer": None if no_explain else (letter or default_letter())}


def _rid(r: dict) -> str:
    return hashlib.sha1(f"{r['date']}|{r['subject']}|{r['body'][:200]}".encode()).hexdigest()[:16]


def handle_topics(d: Path, data: dict, log: dict) -> None:
    cfile = d / "choice.json"
    if cfile.exists():
        return
    topics = data["topics"]
    tg = [{"body": e["text"], "date": e["when"]} for e in (data.get("_tg") or []) if e.get("kind") == "topic"]
    try:
        mails = mailer.find_replies(data["token"])
    except Exception as e:  # noqa: BLE001
        print("Postfach nicht erreichbar:", type(e).__name__)
        mails = []
    for r in list(reversed(tg)) + list(reversed(mails)):  # neueste zuerst
        choice = parse_choice(r["body"], len(topics))
        log["replies"].append({"kind": "topic", "first_line": own_text(r["body"])[:80], "parsed": choice})
        if not choice:
            continue
        choice["received"] = r["date"]
        from . import settings as st_
        if choice.get("explainer") and st_.nur_bug(d.name):
            choice["explainer"], choice["nur_bug"] = None, True  # /nur_bug: heute ohne Erklärvideo
        cfile.write_text(json.dumps(choice, ensure_ascii=False, indent=2))
        ex = next((o for o in data.get("explainers", []) if o.get("letter") == choice.get("explainer")), None)
        ex_txt = (f"<br>Erklärvideo: <b>{choice['explainer']}. {ex['title_de']}</b>" if ex else
                  "<br>Heute kein Erklärvideo.")
        if choice["skip"] and not ex:
            subj, msg = f"{data['token']} Okay – heute kein Video", "Alles klar, heute pausiert die Pipeline."
        elif choice["skip"]:
            subj = f"{data['token']} Erklärvideo übernommen"
            msg = f"Kein Bug des Tages.{ex_txt}<br><br>Das Erklärvideo kommt in ca. 15–25 Minuten zur Freigabe."
        else:
            chosen = [t for t in topics if t["rank"] in choice["ranks"]]
            titles = "<br>".join(f"<b>{t['rank']}. {t['title_de']}</b>" for t in chosen)
            note = f"<br>Dein Hinweis: <i>{choice['note']}</i>" if choice.get("note") else ""
            subj = f"{data['token']} Thema übernommen – Video wird erstellt"
            msg = (f"Übernommen:<br>{titles}{note}{ex_txt}<br><br>Skript, Faktencheck, Stimme und Video entstehen jetzt. "
                   f"In ca. 15–35 Minuten kommen die Mails zur Freigabe.")
        notify.send(subj, msg.replace("Mails zur Freigabe", "Videos zur Freigabe"), re.sub(r"<[^>]+>", "\n", msg))
        return


def handle_video(d: Path, day: str, log: dict, kind: str = "threat", tg: list | None = None) -> None:
    """Freigabe/Änderung für ein Video – per Mail-Antwort oder Telegram (Knopf oder Text)."""
    from .jobs import files, token as tok
    fl = files(d, kind)
    pfile = fl["prod"]
    if not pfile.exists():
        return
    prod = json.loads(pfile.read_text())
    if prod.get("status") == "approved":  # schon freigegeben -> nichts mehr abfragen
        return
    seen_f = d / "processed.json"
    seen = set(json.loads(seen_f.read_text())) if seen_f.exists() else set()
    token = tok(kind, day)
    try:
        mails = mailer.find_replies(token)
    except Exception as e:  # noqa: BLE001  Postfach-Störung darf Telegram-Antworten nicht verschlucken
        print("Postfach nicht erreichbar:", type(e).__name__)
        mails = []
    cands = [(r["date"], own_text(r["body"]), _rid(r)) for r in mails if _rid(r) not in seen]
    for ev in (tg or []):
        if ev.get("kind") == kind and ev.get("day") == day:
            cands.append((ev["when"], ev["text"], f"tg{ev['id']}"))
    for c in cands:
        seen.add(c[2])
    seen_f.write_text(json.dumps(sorted(seen)))
    if not cands:
        return
    received, text, _ = cands[-1]  # nur die neueste Antwort zählt
    log["replies"].append({"kind": kind, "first_line": text[:80]})
    if not text:
        return
    version = len(prod["versions"])
    name = "Erklärvideo" if kind == "explain" else "Bug des Tages"
    last = prod["versions"][-1] if prod["versions"] else {}
    mode = classify(text) if text != "__edit__" else "edit"
    if mode == "approve" and last.get("storyboard"):
        # Storyboard passt -> jetzt erst vertonen und rendern (gleiches Skript)
        fl["fb"].write_text(json.dumps({"text": "Storyboard freigegeben", "received": received, "reuse_script": True,
                                        "from_storyboard": True}, ensure_ascii=False))
        notify.send(f"🎬 {name}: Storyboard freigegeben", "Das Video wird jetzt vertont und gerendert. "
                    "Es kommt in ca. 10–20 Minuten.", f"{token} Storyboard freigegeben.")
    elif mode == "approve":
        prod["status"] = "approved"
        prod["approved"] = {"version": version, "received": received, "note": text}
        pfile.write_text(json.dumps(prod, ensure_ascii=False, indent=2))
        rel = prod["versions"][-1].get("release", "")
        notify.send(f"✅ {name} v{version} freigegeben", "Gleich kommen Videos und Texte zum Hochladen.",
                    f"{token} Version {version} freigegeben. {rel}")
        do_handover(d, day, kind, prod, fl, version, name, rel)
    elif text == "__edit__":
        notify.send(f"✏️ Änderung für {name} v{version}",
                    "Antworte auf <b>diese</b> Nachricht (wischen → Antworten) und schreib, was anders werden soll.",
                    "Änderung", ref={"kind": kind, "day": day})
    else:
        from . import redaktion
        if redaktion.active() and redaktion.open_for(day, kind) and redaktion.add_note(day, kind, text, received):
            # Claude arbeitet schon an diesem Video: Antwort als Nachtrag mitgeben statt neues Feedback anzustoßen
            notify.send(f"📎 {name}: Nachtrag an Claude übergeben",
                        f"<i>{_esc(text)}</i>\nClaude berücksichtigt das vor der nächsten Version.",
                        f"{token} Nachtrag an Claude: {text}")
            return
        if len(prod["versions"]) >= 8:
            notify.send(f"{name}: maximal 8 Versionen erreicht",
                        "Für heute sind 8 Versionen erreicht. Tippe bei der letzten auf ✅ Freigeben.", "Max. 5 Versionen.")
            return
        # Reklamation einordnen und merken: Ton-/Layout-Mängel → nur neu rendern (ohne KI-Neuschreiben),
        # Endprüfung und Text-Redakteur prüfen künftig gezielt auf genau diese Fehler
        from . import reklamation
        cats = reklamation.remember(text, kind, day)
        voice_only = "text" not in cats
        auto = mode == "approve_after"
        fb = {"text": APPROVE_ANY.sub("", text).strip(" .,;!"), "received": received,
              "reuse_script": voice_only, "auto_approve": auto,
              "from_storyboard": auto and bool(last.get("storyboard"))}
        # Gleiche Bearbeitung wie im Claude-Chat: Claude-Redaktion übernimmt (Ursache beheben + neue Version)
        from . import redaktion
        if not redaktion.active():
            fl["fb"].write_text(json.dumps(fb, ensure_ascii=False))
            if auto:
                notify.send(f"🔄✅ {name}: Änderung wird umgesetzt, danach direkt freigegeben",
                            f"Dein Feedback: <i>{_esc(text)}</i>", f"{token} Feedback + Freigabe: {text}")
            else:
                notify.send(f"🔄 {name}: Änderung übernommen – v{version + 1} kommt",
                            f"Dein Feedback: <i>{_esc(text)}</i>", f"{token} Feedback: {text}")
            return
        entry = redaktion.enqueue(day, kind, version, text, cats, fb)
        notify.send(f"🧑‍💻 {name}: Claude-Redaktion übernimmt",
                    f"Dein Feedback: <i>{_esc(text)}</i>\n{redaktion.start_hint(entry)}, behebt die Ursache "
                    "(nicht nur dieses Video) und meldet sich, sobald die neue Version produziert wird. "
                    "Weitere Antworten zu diesem Video gehen als Nachtrag an Claude.",
                    f"{token} Feedback an Claude: {text}")
        return
        if auto:
            notify.send(f"🔄✅ {name}: Änderung wird umgesetzt, danach direkt freigegeben",
                        f"Dein Feedback: <i>{_esc(text)}</i>\nEs kommt kein weiteres Storyboard: Das fertige Video wird "
                        "nach der Änderung automatisch freigegeben und mit Titel und Beschreibung übergeben.",
                        f"{token} Feedback + Freigabe: {text}")
            return
        notify.send(f"🔄 {name}: Änderung übernommen – v{version + 1} kommt",
                    f"Dein Feedback: <i>{_esc(text)}</i>\n" + ("Neues Storyboard kommt in ca. 5–10 Minuten."
                    if last.get("storyboard") else f"Version {version + 1} kommt in ca. 15–25 Minuten."),
                    f"{token} Feedback: {text}")


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def telegram_events(day: str, d: Path) -> list[dict]:
    """Telegram-Klicks/Nachrichten abholen und einem Video (oder der Themenwahl) zuordnen."""
    if not os.environ.get("TELEGRAM_BOT_TOKEN"):
        return []
    try:
        ups = telegram.updates()
    except Exception as e:  # noqa: BLE001
        print("Telegram nicht erreichbar:", e)
        return []
    from .jobs import files
    out = []
    for u in ups:
        when = datetime.fromtimestamp(u.get("date") or 0, timezone.utc).isoformat()
        if u["type"] == "button":
            parts = u["data"].split("|")  # ok|kind|day  oder  edit|kind|day
            if len(parts) >= 3:
                out.append({"kind": parts[1], "day": parts[2], "id": u["message_id"], "when": when,
                            "text": "ok" if parts[0] == "ok" else "__edit__"})
            continue
        txt = u["text"].strip()
        from . import youtube
        if os.environ.get("YOUTUBE_CLIENT_JSON"):
            if youtube.is_redirect(txt):
                try:
                    telegram.send(youtube.handle_redirect(txt))
                except Exception as e:  # noqa: BLE001
                    if "invalid_grant" not in str(e):  # Code schon vom Verbindungs-Lauf eingelöst -> kein Fehler
                        telegram.send(f"⚠️ YouTube-Verbindung fehlgeschlagen: {_esc(str(e)[:200])}")
                continue
        if "accounts.google" in txt and "oauth" in txt.lower():
            telegram.send(youtube.WRONG_LINK_HINT + " Danach /youtube für neue Links.")
            continue
        if youtube.CLIENT_ID_RE.search(txt):
            youtube.CLIENT_ID_FILE.write_text(youtube.CLIENT_ID_RE.search(txt).group(0))
            telegram.send("✅ Client-ID gespeichert. Jetzt /youtube senden.")
            continue
        if txt.lower().startswith("/youtube"):
            import subprocess
            repo = os.environ.get("GITHUB_REPOSITORY", "tfoertsch-automation/content-pipeline")
            r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/dispatches", "-f", "event_type=youtube"],
                               capture_output=True, text=True)
            telegram.send("🔗 YouTube verbinden: Die Links für beide Kanäle kommen in 1–2 Minuten hier an. "
                          "Jeweils mit biteysecurity@gmail.com anmelden, den richtigen Kanal wählen und zustimmen."
                          if r.returncode == 0 else "⚠️ YouTube-Verbindung konnte nicht gestartet werden.")
            continue
        if txt.lower().startswith(("/statistik", "/stats")):
            import subprocess
            repo = os.environ.get("GITHUB_REPOSITORY", "tfoertsch-automation/content-pipeline")
            subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/dispatches", "-f", "event_type=stats"],
                           capture_output=True, text=True)
            telegram.send("📈 Statistik wird abgerufen – kommt in 1–2 Minuten.")
            continue
        if txt.lower().startswith("/kanal"):
            arg = txt.split(None, 1)[1].strip() if len(txt.split(None, 1)) > 1 else ""
            if arg.lower() in ("tiktok", "instagram"):
                sp = STATE / "social.json"
                try:
                    soc = json.loads(sp.read_text())
                except Exception:
                    soc = {}
                soc["platforms"] = sorted(set((soc.get("platforms") or []) + [arg.lower()]))
                sp.write_text(json.dumps(soc, indent=1))
                telegram.send(f"✅ {arg.capitalize()} ist jetzt aktiv – ab der nächsten Übergabe stehen die Verweise darauf in den Texten.")
                continue
            m = re.fullmatch(r"(?:(de|en)\s+)?@?([a-z0-9._]{2,30})", arg.lower())
            if m:
                sp = STATE / "social.json"
                try:
                    soc = json.loads(sp.read_text())
                except Exception:
                    soc = {}
                lg = m.group(1) or ("en" if m.group(2).endswith(("en", ".en", "_en")) and not m.group(2).endswith("_de") else "de")
                soc[lg] = m.group(2)
                sp.write_text(json.dumps(soc, indent=1))
                telegram.send(f"✅ Kanalname <b>@{m.group(2)}</b> gespeichert ({lg.upper()}). "
                              "Er erscheint ab dem nächsten Video im Abspann unter Like, Abo und Kommentar.")
            else:
                telegram.send("Kanalname setzen: <code>/kanal bitey.bug</code> (gilt für DE; für EN: <code>/kanal en bitey.bug.en</code>).")
            continue
        low = txt.lower().strip()
        if low.startswith(("/pause", "/weiter", "/nur_bug", "/nurbug", "/einstellungen")):
            from . import settings as st_
            today_s = datetime.now(BERLIN).strftime("%Y-%m-%d")
            if low.startswith("/pause"):
                m_ = re.search(r"(\d+)", low)
                until = st_.set_pause(int(m_.group(1)) if m_ else 1)
                telegram.send(f"⏸ Pause bis einschließlich <b>{until}</b>: kein Briefing, keine neuen Videos. "
                              "Bereits gestartete Videos laufen noch fertig. Früher weiter: <code>/weiter</code>")
            elif low.startswith("/weiter"):
                st_.resume()
                telegram.send("▶️ Pause beendet – das nächste Briefing kommt morgen früh um ca. 5 Uhr.")
            elif low.startswith(("/nur_bug", "/nurbug")):
                if "aus" in low:
                    st_.set_nur_bug(today_s, aus=True)
                    telegram.send("🎬 Wieder Bug des Tages <b>und</b> Erklärvideo.")
                elif "immer" in low:
                    st_.set_nur_bug(today_s, immer=True)
                    telegram.send("🐞 Ab jetzt dauerhaft nur der Bug des Tages. Zurück: <code>/nur_bug aus</code>")
                else:
                    st_.set_nur_bug(today_s)
                    msg_ = "🐞 Heute nur der Bug des Tages."
                    cf = d / "choice.json"
                    if cf.exists():  # Themenwahl schon getroffen: Erklärvideo für heute streichen, solange nicht freigegeben
                        ch_ = json.loads(cf.read_text())
                        from .jobs import files as jf_
                        pe = jf_(d, "explain")["prod"]
                        approved = pe.exists() and json.loads(pe.read_text()).get("status") == "approved"
                        if ch_.get("explainer") and not approved:
                            ch_["explainer"] = None
                            ch_["nur_bug"] = True
                            cf.write_text(json.dumps(ch_, ensure_ascii=False, indent=2))
                            jf_(d, "explain")["fb"].unlink(missing_ok=True)
                            msg_ += " Das Erklärvideo ist gestrichen."
                        elif approved:
                            msg_ += " (Das Erklärvideo war schon freigegeben und bleibt.)"
                    telegram.send(msg_)
            else:
                telegram.send(st_.summary())
            continue
        if txt.lower().startswith(("/hilfe", "/help")):
            telegram.send("<b>Befehle</b>\n/status – was wartet, was läuft, was ist freigegeben\n"
                          "/wunsch THEMA – Themenwunsch (z. B. aus Instagram-Kommentaren) fürs Briefing\n/plan – Upload-Plan: wann welches Video wohin (ist auch oben angeheftet)\n/statistik – Aufrufe, Abos und Wiedergabedauer beider Kanäle\n/kanal NAME – Instagram/TikTok-Name im Abspann einblenden\n/kanal tiktok – TikTok-Konto ist fertig, Verweise aktivieren\n/youtube – YouTube-Kanäle verbinden\n/pause 3 – 3 Tage aussetzen (Urlaub) · /weiter – wieder starten\n/nur_bug – heute ohne Erklärvideo (/nur_bug immer, /nur_bug aus)\n/einstellungen – was gerade eingestellt ist\n\nAuf ein Storyboard oder Video antworten: "
                          "„ok“ = weiter, jeder andere Text = Änderungswunsch.")
            continue
        if re.match(r"(?i)^(/?rückblick|/?rueckblick|/?wochenrückblick)\b[:\s]", txt + " "):
            fbt = re.sub(r"(?i)^/?(wochen)?r(ü|ue)ckblick[:\s]*", "", txt).strip()
            if fbt:
                from . import redaktion
                redaktion.enqueue(datetime.now(BERLIN).strftime("%Y-%m-%d"), "weekly", 0, fbt, ["text"], {})
                telegram.send(f"🧑‍💻 Wochenrückblick: Claude-Redaktion übernimmt\nDein Feedback: <i>{html.escape(fbt)}</i>")
            else:
                telegram.send("Feedback zum Wochenrückblick: <code>Rückblick: Kapitel 2 kürzer</code>")
            continue
        if txt.lower().startswith("/wunsch"):
            topic = txt.split(None, 1)[1].strip() if len(txt.split(None, 1)) > 1 else ""
            if topic:
                from . import comments
                comments.save(comments.add_wish(topic, "Telegram/Instagram"))
                telegram.send(f"💡 Themenwunsch <b>{html.escape(topic)}</b> gespeichert – kommt ins nächste Briefing.")
            else:
                telegram.send("Themenwunsch speichern: <code>/wunsch Sind Passwort-Manager sicher?</code>")
            continue
        if txt.lower().startswith("/plan"):
            from . import plan
            plan.refresh(force_new=True)
            continue
        mp = re.fullmatch(r"/?(ig|yt|insta|youtube|beide|hochgeladen)[_ ]+(\d{4}[be])(@\w+)?", txt.strip().lower())
        if mp:
            from . import plan
            plats = {"ig": ["ig"], "insta": ["ig"], "yt": ["yt"], "youtube": ["yt"]}.get(mp.group(1), ["yt", "ig"])
            msgs = [plan.mark(p_, mp.group(2), only_set=len(plats) > 1) for p_ in plats]
            plan.refresh()
            telegram.send("\n".join(msgs) + "\n📅 Upload-Plan oben aktualisiert (/plan schickt ihn neu).")
            continue
        if txt.lower().startswith("/status"):
            telegram.send(status_text(day))
            continue
        if txt.startswith("/start"):
            telegram.send("👋 Hallo! Hier kommen ab jetzt deine Bitey-Videos zur Freigabe.")
            continue
        ref = telegram.ref_of(u.get("reply_to"))
        if ref:
            out.append({**ref, "id": u["message_id"], "when": when, "text": txt})
            continue
        # ohne Bezug: Themenwahl, falls offen – sonst das einzige wartende Video
        if (d / "topics.json").exists() and not (d / "choice.json").exists():
            out.append({"kind": "topic", "day": day, "id": u["message_id"], "when": when, "text": txt})
            continue
        waiting = [k for k in ("threat", "explain") if files(d, k)["prod"].exists()
                   and json.loads(files(d, k)["prod"].read_text()).get("status") == "awaiting_approval"]
        if len(waiting) == 1:
            out.append({"kind": waiting[0], "day": day, "id": u["message_id"], "when": when, "text": txt})
        else:
            telegram.send("Bitte <b>antworte direkt auf das Video</b>, das du meinst (wischen → Antworten), "
                          "oder nutze die Knöpfe darunter.")
    return out


def do_handover(d: Path, day: str, kind: str, prod: dict, fl: dict, version: int, name: str, rel: str) -> bool:
    """Übergabe (Videos + Titel/Beschreibung). Merkt sich Erfolg; Fehlschläge werden bei der nächsten Prüfung
    automatisch wiederholt (höchstens 3-mal)."""
    v = prod["versions"][-1]
    try:
        from . import handover
        script = json.loads(fl["script"](version).read_text())
        handover.send(kind, day, prod, script)
        v["handed_over"] = True
        try:  # Archiv-Agent: fertiges Video dauerhaft eintragen (Schutz vor Duplikaten)
            from . import archiv
            tp = json.loads((d / "topics.json").read_text())
            ch = json.loads((d / "choice.json").read_text())
            topic = (next((t for t in tp.get("topics", []) if t.get("rank") in ch.get("ranks", [])), {})
                     if kind == "threat" else
                     next((o for o in tp.get("explainers", []) if o.get("letter") == ch.get("explainer")), {}))
            archiv.record(day, kind, version, script, topic, v.get("release", ""))
        except Exception as e:  # noqa: BLE001
            print("Archiv: Eintrag fehlgeschlagen:", e)
            notify.send("⚠️ Archiv-Agent", f"Video {html.escape(name)} {day} konnte nicht im Archiv gespeichert werden: "
                        f"{html.escape(str(e)[:150])}", str(e), important=True)
        v.pop("handover_error", None)
        ok = True
    except Exception as e:  # noqa: BLE001
        print("Übergabe fehlgeschlagen:", e)
        v["handover_tries"] = v.get("handover_tries", 0) + 1
        v["handover_error"] = str(e)[:200]
        ok = False
        if v["handover_tries"] >= 3:
            notify.send(f"⚠️ Übergabe {name} fehlgeschlagen", f'Videos liegen hier: <a href="{rel}">Release</a>', rel,
                        important=True)
        else:
            notify.send(f"⏳ Übergabe {name} hat nicht geklappt", "Ich versuche es in wenigen Minuten automatisch erneut.",
                        "Übergabe wird wiederholt")
    fl["prod"].write_text(json.dumps(prod, ensure_ascii=False, indent=2))
    return ok


def retry_handovers(days: list[str]) -> None:
    """Freigegebene Videos, deren Übergabe noch fehlt, erneut übergeben."""
    from .jobs import files
    names = {"threat": "Bug des Tages", "explain": "Erklärvideo"}
    for x in days:
        dx = STATE / x
        for kind in ("threat", "explain"):
            fl = files(dx, kind)
            if not fl["prod"].exists():
                continue
            prod = json.loads(fl["prod"].read_text())
            v = prod["versions"][-1] if prod["versions"] else {}
            if (prod.get("status") == "approved" and v.get("handover_error") and not v.get("handed_over")
                    and v.get("handover_tries", 0) < 3):
                print(f"Übergabe wird wiederholt: {x} {kind} v{v.get('version')}")
                do_handover(dx, x, kind, prod, fl, v["version"], names[kind], v.get("release", ""))


def status_text(day: str) -> str:
    """Kurzer Überblick für /status in Telegram."""
    from .jobs import backfill_days, files
    names = {"awaiting_approval": "wartet auf deine Antwort", "approved": "freigegeben", "producing": "in Arbeit ⏳"}
    from . import progress
    live = progress.read()
    queue = (live.get("_queue") or {}).get("items") or []
    lines = ["<b>Stand</b>"]
    for x in [day, *[b for b in backfill_days() if b != day and not day_done(STATE / b)]]:
        dx = STATE / x
        if not (dx / "topics.json").exists():
            lines.append(f"{x}: noch kein Briefing")
            continue
        if not (dx / "choice.json").exists():
            lines.append(f"{x}: Themenwahl offen (Antwort auf die Briefing-Mail)")
            continue
        ch = json.loads((dx / "choice.json").read_text())
        for kind, label in (("threat", "Bug des Tages"), ("explain", "Erklärvideo")):
            p = files(dx, kind)["prod"]
            if not p.exists() or (kind == "threat" and ch.get("skip")) or (kind == "explain" and not ch.get("explainer")):
                continue
            pr = json.loads(p.read_text())
            if pr.get("status") == "duplicate":
                continue  # bewusst gestoppt – kein offener Punkt
            v = pr["versions"][-1] if pr["versions"] else {}
            what = "Storyboard" if v.get("storyboard") else (f"Video v{v.get('version')}" if v else "")
            key = f"{x}:{kind}"
            dd = f"{x[8:10]}.{x[5:7]}."
            lp = live.get(key)
            if lp and lp.get("step") != "Fehler":
                started = datetime.fromisoformat(lp["started"])
                mins = int((datetime.now(timezone.utc) - started).total_seconds() // 60)
                n, of = lp.get("n"), lp.get("of")
                bar = ("▰" * n + "▱" * (of - n)) if n and of else ""
                what_now = "Storyboard" if lp.get("stage") == "storyboard" else "Video"
                lines.append(f"⏳ <b>{dd} {label}</b> – {what_now} v{lp.get('version')} in Arbeit (seit {mins} Min.)\n"
                             f"   {bar} Schritt {n}/{of}: {lp.get('step')}"
                             + (f"\n   <i>{_esc(lp['detail'])}</i>" if lp.get("detail") else ""))
                continue
            if lp and lp.get("step") == "Fehler":
                lines.append(f"❌ <b>{dd} {label}</b>: letzter Versuch fehlgeschlagen – {_esc(lp.get('detail', ''))[:100]}")
                continue
            fb_ = files(dx, kind)["fb"].exists()
            if fb_:
                pos = next((i + 1 for i, q in enumerate(queue) if q.startswith(x) and label in q), None)
                lines.append(f"⏸ <b>{dd} {label}</b>: Änderung angenommen, wartet auf Produktion"
                             + (f" (Platz {pos} in der Warteschlange)" if pos else ""))
                continue
            icon = {"awaiting_approval": "👉", "approved": "✅"}.get(pr.get("status"), "•")
            lines.append(f"{icon} <b>{dd} {label}</b>: {what} – {names.get(pr.get('status'), pr.get('status'))}")
    if queue:
        lines.append("\n<b>Danach in der Warteschlange:</b>\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(queue, 1)))
    return "\n".join(lines)


def day_done(d: Path) -> bool:
    """True, wenn Themenwahl getroffen und jedes beauftragte Video freigegeben (oder nicht beauftragt) ist."""
    cfile = d / "choice.json"
    if not cfile.exists():
        return False
    choice = json.loads(cfile.read_text())
    from .jobs import files
    wanted = {"threat": not choice.get("skip"), "explain": bool(choice.get("explainer"))}
    for kind, want in wanted.items():
        if not want:
            continue
        p = files(d, kind)["prod"]
        if not p.exists() or json.loads(p.read_text()).get("status") not in ("approved", "duplicate"):
            return False  # Duplikate sind erledigt (wurden bewusst gestoppt)
    return True


def open_items(d: Path) -> list[str]:
    """Was wartet heute noch auf eine Antwort von dir?"""
    if not (d / "topics.json").exists():
        return []
    if not (d / "choice.json").exists():
        return ["Themenwahl im Security Briefing"]
    choice = json.loads((d / "choice.json").read_text())
    from .jobs import files
    out = []
    for kind, want, name in (("threat", not choice.get("skip"), "Bug des Tages"),
                             ("explain", bool(choice.get("explainer")), "Erklärvideo")):
        if not want:
            continue
        p = files(d, kind)["prod"]
        if p.exists():
            st = json.loads(p.read_text()).get("status")
            if st != "approved" and not files(d, kind)["fb"].exists():
                out.append(f"Freigabe {name} (Version {len(json.loads(p.read_text()).get('versions', []))})")
    return out


def final_reminder(day: str, d: Path) -> None:
    """Abschlussprüfung 12 Uhr: wenn noch etwas offen ist, Erinnerung per Mail + Status für die Push-Nachricht."""
    items = open_items(d)
    (STATE / "status").mkdir(parents=True, exist_ok=True)
    (STATE / "status" / "final.json").write_text(json.dumps(
        {"day": day, "open": items, "time": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False, indent=2))
    if not items:
        print("Abschlussprüfung: nichts offen.")
        return
    tok = json.loads((d / "topics.json").read_text()).get("token", f"[KEV-{day}]")
    li = "".join(f"<li>{x}</li>" for x in items)
    html = (f"<b>Heute ist noch offen:</b><ul>{li}</ul>Themenwahl: Antwort auf die Briefing-Mail (z. B. „1 B“). "
            f"Videos: ✅ unter dem Video oder Antwort mit deiner Änderung. Ohne Antwort wird heute nichts veröffentlicht.")
    notify.send(f"⏰ {tok} Erinnerung: noch offen", html, "Heute noch offen: " + ", ".join(items), important=True)
    print("Erinnerung verschickt:", items)


def main() -> int:
    day = datetime.now(timezone.utc).astimezone(BERLIN).strftime("%Y-%m-%d")
    d = STATE / day
    tfile = d / "topics.json"
    log = {"time": datetime.now(timezone.utc).isoformat(), "replies": []}
    from .jobs import backfill_days
    extra = [x for x in backfill_days() if x != day and (STATE / x / "topics.json").exists() and not day_done(STATE / x)]
    if tfile.exists() and day_done(d) and not extra:
        print("Heute alles erledigt – nur Befehle (/plan, /status …) werden verarbeitet.")
        telegram_events(day, d)
        retry_handovers([day, *backfill_days()])
        try:
            from . import archiv
            archiv.sync_youtube()
        except Exception as e:  # noqa: BLE001
            print("Archiv: YouTube-Abgleich:", e)
    elif tfile.exists() or extra:
        data = json.loads(tfile.read_text()) if tfile.exists() else {"token": ""}
        log["token"] = data["token"]
        tg = telegram_events(day, d)
        manual = STATE.parent / ".github" / "approve-now"  # Freigabe, die per Chat an Claude ging
        if manual.exists():
            for line in manual.read_text().splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[0] == day and parts[1] in ("threat", "explain"):
                    tg.append({"kind": parts[1], "day": day, "id": 0,
                               "when": datetime.now(timezone.utc).isoformat(), "text": "ok"})
        try:
            from . import redaktion
            redaktion.fallback()
        except Exception as e:  # noqa: BLE001
            print("Redaktion-Fallback:", e)
        if tfile.exists():
            handle_topics(d, {**data, "_tg": tg}, log)
            handle_video(d, day, log, "threat", tg)
            handle_video(d, day, log, "explain", tg)
        retry_handovers([day, *backfill_days()])
        try:
            from . import archiv
            archiv.sync_youtube()  # höchstens alle 6 h: welche Videos sind wirklich online?
        except Exception as e:  # noqa: BLE001
            print("Archiv: YouTube-Abgleich:", e)
        for x in extra:  # Nachhol-Videos älterer Tage
            handle_video(STATE / x, x, log, "threat", tg)
            handle_video(STATE / x, x, log, "explain", tg)
    else:
        print("Heute noch kein Briefing.")
        telegram_events(day, d)
    try:
        from . import plan
        plan.refresh()  # angehefteten Upload-Plan aktuell halten
    except Exception as e:  # noqa: BLE001
        print("Upload-Plan:", e)
    if log["replies"]:  # nur bei neuen Antworten schreiben -> keine leeren Commits
        (STATE / "status").mkdir(parents=True, exist_ok=True)
        (STATE / "status" / "reply.json").write_text(json.dumps(log, ensure_ascii=False, indent=2))

    if os.environ.get("FINAL_CHECK") == "1":
        final_reminder(day, d)

    from .jobs import pending_jobs
    from .jobs import llm_cooldown
    pj = [j for x in [day, *backfill_days()] for j in pending_jobs(x)]
    need = bool(pj) and (not llm_cooldown() or any(j.get("reuse_script") for j in pj))
    print("Produktion nötig:", need)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"produce={'true' if need else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
