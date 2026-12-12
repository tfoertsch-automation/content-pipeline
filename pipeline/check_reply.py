"""Liest deine Antwort auf die Themen-Mail und speichert die Auswahl."""
from __future__ import annotations

import json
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


def parse_choice(body: str, n_topics: int) -> dict | None:
    lines = []
    for line in body.splitlines():
        if QUOTE_START.match(line.strip()):
            break
        if line.strip():
            lines.append(line.strip())
    own = " ".join(lines)[:500]
    if not own:
        return None
    if re.match(r"^(nix|nichts|skip|kein|keins|none)\b", own, re.I):
        return {"skip": True, "note": own}
    # Füllwörter am Anfang erlauben: "Thema 2", "Nr. 3", "Ich nehme 1", "Nummer 2 bitte"
    own2 = re.sub(r"^(ich\s+nehme|nimm|bitte|gerne|thema|themen|nr\.?|nummer|number|topic|#|\s)+", "", own, flags=re.I)
    m = re.match(r"^\s*([1-9])(?!\d)(?:\s*(?:,|\+|&|und|and)\s*([1-9])(?!\d))*", own2, re.I)
    if m:
        nums = [int(x) for x in re.findall(r"[1-9]", m.group(0)) if 1 <= int(x) <= n_topics]
        note = own2[m.end():].strip(" -–:,.")
    else:
        # Notfall: erste einzelne Ziffer im Text, die zu einem Thema passt
        m = re.search(r"(?<!\d)([1-9])(?!\d)", own)
        nums = [int(m.group(1))] if m and 1 <= int(m.group(1)) <= n_topics else []
        note = own
    if not nums:
        return None
    return {"skip": False, "ranks": nums, "note": note}


def main() -> int:
    day = datetime.now(timezone.utc).astimezone(BERLIN).strftime("%Y-%m-%d")
    d = STATE / day
    tfile, cfile = d / "topics.json", d / "choice.json"
    if not tfile.exists():
        print("Heute noch keine Themen-Mail.")
        return 0
    if cfile.exists():
        print("Auswahl schon gespeichert.")
        return 0
    data = json.loads(tfile.read_text())
    topics = data["topics"]
    replies = mailer.find_replies(data["token"])
    log = {"time": datetime.now(timezone.utc).isoformat(), "token": data["token"], "replies": []}
    (STATE / "status").mkdir(parents=True, exist_ok=True)
    for r in reversed(replies):  # neueste zuerst
        choice = parse_choice(r["body"], len(topics))
        own = next((l.strip() for l in r["body"].splitlines() if l.strip()), "")[:80]
        log["replies"].append({"subject": r["subject"][:80], "first_line": own, "parsed": choice})
        (STATE / "status" / "reply.json").write_text(json.dumps(log, ensure_ascii=False, indent=2))
        if not choice:
            continue
        choice["received"] = r["date"]
        cfile.write_text(json.dumps(choice, ensure_ascii=False, indent=2))
        if choice["skip"]:
            subj, msg = f"{data['token']} Okay – heute kein Video", "Alles klar, heute pausiert die Pipeline."
        else:
            chosen = [t for t in topics if t["rank"] in choice["ranks"]]
            titles = "<br>".join(f"<b>{t['rank']}. {t['title_de']}</b>" for t in chosen)
            note = f"<br>Dein Hinweis: <i>{choice['note']}</i>" if choice.get("note") else ""
            subj = f"{data['token']} Thema übernommen"
            msg = f"Übernommen:<br>{titles}{note}<br><br>Ab Etappe 2 entsteht daraus automatisch das Skript und das Video."
        mailer.send_html(subj, f'<div style="font-family:Arial,sans-serif">{msg}</div>',
                         re.sub(r"<[^>]+>", "\n", msg))
        print("Auswahl gespeichert:", choice)
        return 0
    (STATE / "status" / "reply.json").write_text(json.dumps(log, ensure_ascii=False, indent=2))
    print(f"{len(replies)} Antwort(en) gefunden, aber keine Auswahl erkennbar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
