"""Liest deine Antworten: Themenwahl (Briefing) und Freigabe/Änderung (Video)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import mailer

BERLIN = ZoneInfo("Europe/Berlin")
STATE = Path(__file__).resolve().parent.parent / "state"
QUOTE_START = re.compile(r"^(>|-{2,}|Am .+ schrieb|On .+ wrote|Von:|From:|Gesendet:|Sent:|"
                         r"(mit )?(freundlichen|besten|viele|liebe|lg|vg|mfg)\b.*gr(ü|ue)(ß|ss)|gru(ß|ss)\b|"
                         r"cheers|best regards|von meinem)", re.I)
APPROVE = re.compile(r"^(ok(ay)?|passt|freigabe|freigegeben|go|ja|yes|top|perfekt|läuft|lgtm|👍)\b", re.I)


def own_text(body: str) -> str:
    lines = []
    for line in body.splitlines():
        if QUOTE_START.match(line.strip()):
            break
        if line.strip():
            lines.append(line.strip())
    return " ".join(lines)[:1000]


LETTER = re.compile(r"(?:(?<=\d)|(?<=\s)|(?<=^)|(?<=[,;:+&]))([abcABC])(?=$|\s|[.,;:!)\-–])")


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
    for r in reversed(mailer.find_replies(data["token"])):  # neueste zuerst
        choice = parse_choice(r["body"], len(topics))
        log["replies"].append({"kind": "topic", "first_line": own_text(r["body"])[:80], "parsed": choice})
        if not choice:
            continue
        choice["received"] = r["date"]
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
        mailer.send_html(subj, f'<div style="font-family:Arial,sans-serif">{msg}</div>',
                         re.sub(r"<[^>]+>", "\n", msg))
        return


def handle_video(d: Path, day: str, log: dict, kind: str = "threat") -> None:
    from .jobs import files, token as tok
    fl = files(d, kind)
    pfile = fl["prod"]
    if not pfile.exists():
        return
    prod = json.loads(pfile.read_text())
    if prod.get("status") == "approved":  # schon freigegeben -> Postfach nicht mehr anfassen
        return
    seen_f = d / "processed.json"
    seen = set(json.loads(seen_f.read_text())) if seen_f.exists() else set()
    token = tok(kind, day)
    replies = [r for r in mailer.find_replies(token) if _rid(r) not in seen]
    if not replies or prod.get("status") == "approved":
        for r in replies:
            seen.add(_rid(r))
        seen_f.write_text(json.dumps(sorted(seen)))
        return
    r = replies[-1]  # nur die neueste unbearbeitete Antwort zählt
    for x in replies:
        seen.add(_rid(x))
    seen_f.write_text(json.dumps(sorted(seen)))
    text = own_text(r["body"])
    log["replies"].append({"kind": kind, "first_line": text[:80]})
    if not text:
        return
    version = len(prod["versions"])
    if APPROVE.match(text) and len(text) < 60:
        prod["status"] = "approved"
        prod["approved"] = {"version": version, "received": r["date"], "note": text}
        pfile.write_text(json.dumps(prod, ensure_ascii=False, indent=2))
        rel = prod["versions"][-1].get("release", "")
        mailer.send_html(f"{token} Version {version} freigegeben ✔",
                         f'<div style="font-family:Arial,sans-serif">Version {version} ist freigegeben.<br>'
                         f'Der automatische Upload folgt mit Etappe 3. Bis dahin liegen die Videos hier: '
                         f'<a href="{rel}">{rel}</a></div>', f"Version {version} freigegeben. {rel}")
    else:
        if len(prod["versions"]) >= 5:
            mailer.send_html(f"{token} Maximal 5 Versionen erreicht",
                             '<div style="font-family:Arial,sans-serif">Für heute sind 5 Versionen erreicht. '
                             'Antworte mit <code>ok</code>, um die letzte freizugeben.</div>', "Max. 5 Versionen.")
            return
        voice_only = (re.search(r"stimme|sprecher|klang|voice|aussprache|robot", text, re.I) is not None
                      and re.search(r"hook|skript|text|szene|titel|quelle|version|cve|terminal|panel|bild|farbe",
                                    re.sub(r"stimme\w*", "", text, flags=re.I), re.I) is None)
        fl["fb"].write_text(json.dumps({"text": text, "received": r["date"],
                                                             "reuse_script": voice_only}, ensure_ascii=False))
        mailer.send_html(f"{token} Änderung übernommen – Version {version + 1} kommt",
                         f'<div style="font-family:Arial,sans-serif">Dein Feedback: <i>{text}</i><br>'
                         f'Version {version + 1} kommt in ca. 15–25 Minuten.</div>', f"Feedback: {text}")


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
        if not p.exists() or json.loads(p.read_text()).get("status") != "approved":
            return False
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
    from . import mailer
    tok = json.loads((d / "topics.json").read_text()).get("token", f"[KEV-{day}]")
    li = "".join(f"<li>{x}</li>" for x in items)
    html = (f"<div style='font-family:Arial,sans-serif;font-size:15px'><p><b>Heute ist noch offen:</b></p><ul>{li}</ul>"
            f"<p>Antworte einfach auf die jeweilige Mail (z. B. „1“, „ok“ oder deine Änderung). "
            f"Ohne Antwort wird heute nichts veröffentlicht.</p></div>")
    mailer.send_html(f"{tok} Erinnerung: noch offen – " + ", ".join(items), html, "Heute noch offen: " + ", ".join(items))
    print("Erinnerung verschickt:", items)


def main() -> int:
    day = datetime.now(timezone.utc).astimezone(BERLIN).strftime("%Y-%m-%d")
    d = STATE / day
    tfile = d / "topics.json"
    log = {"time": datetime.now(timezone.utc).isoformat(), "replies": []}
    if tfile.exists() and day_done(d):
        print("Heute alles erledigt – Postfach wird nicht geprüft.")
    elif tfile.exists():
        data = json.loads(tfile.read_text())
        log["token"] = data["token"]
        handle_topics(d, data, log)
        handle_video(d, day, log, "threat")
        handle_video(d, day, log, "explain")
    else:
        print("Heute noch kein Briefing.")
    if log["replies"]:  # nur bei neuen Antworten schreiben -> keine leeren Commits
        (STATE / "status").mkdir(parents=True, exist_ok=True)
        (STATE / "status" / "reply.json").write_text(json.dumps(log, ensure_ascii=False, indent=2))

    if os.environ.get("FINAL_CHECK") == "1":
        final_reminder(day, d)

    from .jobs import pending_jobs
    need = bool(pending_jobs(day))
    print("Produktion nötig:", need)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"produce={'true' if need else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
