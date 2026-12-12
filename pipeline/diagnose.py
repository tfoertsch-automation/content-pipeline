"""Diagnose: Wo landen die Mails? Funktioniert der Gemini-Key?"""
from __future__ import annotations

import email
import imaplib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import llm, mailer

OUT = Path(__file__).resolve().parent.parent / "state" / "status" / "diagnose.json"


def main() -> int:
    res: dict = {"time": datetime.now(timezone.utc).isoformat()}
    try:
        models = llm.candidate_models()
        res["gemini"] = {"ok": True, "first_models": models[:5]}
    except Exception as e:  # noqa: BLE001
        res["gemini"] = {"ok": False, "error": llm.redact(str(e))[:300]}
    try:
        mid = mailer.send_html("[KEV-TEST] Testmail der Pipeline",
                               "<p>Testmail – wenn du das liest, funktioniert der Versand.</p>",
                               "Testmail – wenn du das liest, funktioniert der Versand.")
        res["send"] = {"ok": True}
    except Exception as e:  # noqa: BLE001
        res["send"] = {"ok": False, "error": str(e)[:300]}
    user, pw = mailer._creds()
    res["user_domain"] = user.split("@")[-1]
    found = []
    try:
        import time
        time.sleep(40)
        with imaplib.IMAP4_SSL(mailer.IMAP_HOST, mailer.IMAP_PORT) as m:
            m.login(user, pw)
            typ, boxes = m.list()
            names = []
            for b in boxes or []:
                line = b.decode("utf-8", "replace")
                mm = re.search(r'"([^"]*)"\s*$|\s(\S+)\s*$', line)
                name = (mm.group(1) or mm.group(2)) if mm else line
                names.append(name)
            res["folders"] = names
            for name in names:
                try:
                    typ, _ = m.select(f'"{name}"', readonly=True)
                    if typ != "OK":
                        continue
                    typ, data = m.search(None, "SUBJECT", '"KEV-"')
                    for num in (data[0] or b"").split()[-10:]:
                        typ, raw = m.fetch(num, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE)])")
                        h = email.message_from_bytes(raw[0][1])
                        found.append({"folder": name, "subject": str(email.header.make_header(
                            email.header.decode_header(h.get("Subject", "")))), "date": h.get("Date")})
                except Exception as e:  # noqa: BLE001
                    found.append({"folder": name, "error": str(e)[:100]})
        res["imap_ok"] = True
    except Exception as e:  # noqa: BLE001
        res["imap_ok"] = False
        res["imap_error"] = str(e)[:300]
    res["found"] = found
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
