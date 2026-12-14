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


def research_only() -> dict:
    from . import script_agent, explainers
    out: dict = {}
    topic = next(t for t in explainers.BACKLOG if t["id"] == "auth-bypass")
    logs = []
    try:
        brief, urls = script_agent.research_brief(topic, log=logs.append)
        out["brief_len"], out["brief_start"], out["urls"] = len(brief), brief[:500], urls
    except Exception as e:  # noqa: BLE001
        out["brief_error"] = llm.redact(str(e))[:400]
    try:
        text, srcs, model = llm.generate_grounded("Was ist ein Authentication Bypass? Antworte in 2 Sätzen.")
        out["grounding_raw"] = {"model": model, "n_sources": len(srcs), "text": text[:200]}
    except Exception as e:  # noqa: BLE001
        out["grounding_raw_error"] = llm.redact(str(e))[:400]
    sch = script_agent.scholar_sources(topic["scholar_query"], log=logs.append)
    out["scholar"] = [{"url": x["url"], "text": x["text"][:160]} for x in sch]
    out["logs"] = logs
    return out


def main() -> int:
    res: dict = {"time": datetime.now(timezone.utc).isoformat()}
    import os as _o
    if _o.environ.get("DIAG_ONLY") == "research":
        res.update(research_only())
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    try:
        models = llm.candidate_models()
        res["gemini"] = {"ok": True, "first_models": models[:5]}
    except Exception as e:  # noqa: BLE001
        res["gemini"] = {"ok": False, "error": llm.redact(str(e))[:300]}
    try:
        from . import tts
        import os as _os
        key = _os.environ.get("GEMINI_API_KEY", "").strip()
        res["tts_models"] = tts._tts_models(key)
        import requests as _rq
        tries = []
        for model in res["tts_models"][:4]:
            body = {"contents": [{"parts": [{"text": "Sag ruhig: Guten Morgen."}]}],
                    "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": "Charon"}}}}}
            r = _rq.post(f"{tts.GEMINI_API}/models/{model}:generateContent", headers={"x-goog-api-key": key},
                         json=body, timeout=120)
            tries.append({"model": model, "status": r.status_code, "body": llm.redact(r.text[:300]) if r.status_code != 200 else "ok"})
        res["tts_tries"] = tries
        import traceback as _tb
        from pathlib import Path as _P
        _P("/tmp/diag_tts").mkdir(parents=True, exist_ok=True)
        try:
            meta = tts._synth_gemini([{"text": "FortiManager im Netz: Angreifer übernehmen Systeme.", "keyword": "x"},
                                      {"text": "Know the bite. Sleep tight.", "keyword": "y"}], "de", _P("/tmp/diag_tts"))
            res["tts_full"] = {k: meta.get(k) for k in ("engine", "voice", "duration", "align_ratio")}
            res["tts_words"] = meta["words"][:8]
        except Exception:  # noqa: BLE001
            res["tts_full_error"] = llm.redact(_tb.format_exc()[-1500:])
    except Exception as e:  # noqa: BLE001
        res["tts_error"] = llm.redact(str(e))[:300]
    if _os.environ.get("SKIP_MAIL") == "1":
        res["send"] = "übersprungen"
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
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
