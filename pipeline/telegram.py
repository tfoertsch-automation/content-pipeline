"""Telegram-Bot: Benachrichtigungen, Videos zur Freigabe mit Knöpfen, Antworten abholen.

Nur Standardbibliothek (läuft auch im Antwort-Workflow ohne Setup). Ohne Server: Klicks und Nachrichten werden
bei jeder Antwortprüfung per getUpdates abgeholt. Token kommt aus dem Secret TELEGRAM_BOT_TOKEN, die Chat-ID
wird beim ersten Kontakt aus der ersten Nachricht an den Bot gelernt (state/telegram.json)."""
from __future__ import annotations

import json
import time
import os
import uuid
import urllib.parse
import urllib.request
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
CFG = STATE / "telegram.json"


def _token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def _cfg() -> dict:
    return json.loads(CFG.read_text()) if CFG.exists() else {}


def _save(c: dict) -> None:
    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(c, ensure_ascii=False, indent=2))


def enabled() -> bool:
    return bool(_token() and (_cfg().get("chat_id") or os.environ.get("TELEGRAM_CHAT_ID")))


def chat_id() -> str:
    return str(_cfg().get("chat_id") or os.environ.get("TELEGRAM_CHAT_ID", ""))


def _redact(s: str) -> str:
    t = _token()
    return s.replace(t, "***") if t else s


def _call(method: str, params: dict | None = None, files: dict | None = None, timeout: int = 60) -> dict:
    url = f"https://api.telegram.org/bot{_token()}/{method}"
    if files:
        boundary = uuid.uuid4().hex
        body = b""
        for k, v in (params or {}).items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
        for k, (name, data, mime) in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\n"
                     f"Content-Type: {mime}\r\n\r\n").encode() + data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(params or {}).encode())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(_redact(f"Telegram {method}: {e}")) from None
    if not data.get("ok"):
        raise RuntimeError(_redact(f"Telegram {method}: {data.get('description')}"))
    return data["result"]


def _kb(buttons: list[list[tuple[str, str]]] | None) -> dict:
    if not buttons:
        return {}
    return {"reply_markup": json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]
                                                            for row in buttons]})}


def send(text: str, buttons=None, ref: dict | None = None) -> int:
    """HTML-Nachricht (max. 4096 Zeichen). ref wird zur Nachricht gemerkt (für Antworten per 'Antworten')."""
    res = _call("sendMessage", {"chat_id": chat_id(), "text": text[:4000], "parse_mode": "HTML",
                                "disable_web_page_preview": "true", **_kb(buttons)})
    _remember(res["message_id"], ref)
    return res["message_id"]


def send_file(path: Path, caption: str = "", kind: str = "video", buttons=None, ref: dict | None = None,
              name: str | None = None) -> int:
    method, field, mime = {"video": ("sendVideo", "video", "video/mp4"), "photo": ("sendPhoto", "photo", "image/jpeg"),
                           "document": ("sendDocument", "document", "application/octet-stream")}[kind]
    res = _call(method, {"chat_id": chat_id(), "caption": caption[:1000], "parse_mode": "HTML",
                         **({"supports_streaming": "true"} if kind == "video" else {}), **_kb(buttons)},
                files={field: (name or path.name, path.read_bytes(), mime)}, timeout=180)
    _remember(res["message_id"], ref)
    return res["message_id"]


def _remember(mid: int, ref: dict | None) -> None:
    if not ref:
        return
    c = _cfg()
    m = c.setdefault("messages", {})
    m[str(mid)] = ref
    if len(m) > 300:  # nur die letzten behalten
        for k in sorted(m, key=int)[:-300]:
            m.pop(k)
    _save(c)


def ref_of(mid: int | None) -> dict | None:
    return _cfg().get("messages", {}).get(str(mid)) if mid else None


def updates() -> list[dict]:
    """Neue Klicks/Nachrichten seit dem letzten Abruf. Lernt beim ersten Kontakt die Chat-ID."""
    c = _cfg()
    res = _call("getUpdates", {"offset": c.get("offset", 0), "timeout": 0,
                               "allowed_updates": json.dumps(["message", "callback_query"])})
    out = []
    known = [int(k) for k in c.get("messages", {})]
    for u in res:
        rt = ((u.get("message") or {}).get("reply_to_message") or {}).get("message_id")
        young = time.time() - ((u.get("message") or {}).get("date") or 0) < 90 * 60
        if rt and young and str(rt) not in c.get("messages", {}) and (not known or rt > max(known)):
            # Antwort auf ein Video, dessen Produktion ihren Stand noch nicht gespeichert hat:
            # NICHT verbrauchen, beim nächsten Abruf erneut zuordnen
            break
        c["offset"] = u["update_id"] + 1
        msg = u.get("message") or (u.get("callback_query") or {}).get("message") or {}
        cid = str((msg.get("chat") or {}).get("id", ""))
        if not c.get("chat_id") and u.get("message"):
            c["chat_id"] = cid  # erster Kontakt: dieser Chat gehört dem Betreiber
        if cid != str(c.get("chat_id")):
            continue  # fremde Chats ignorieren
        if u.get("callback_query"):
            cq = u["callback_query"]
            try:
                _call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Angekommen ✔"})
            except RuntimeError:
                pass  # Klick ist evtl. zu alt – egal, wird trotzdem verarbeitet
            out.append({"type": "button", "data": cq.get("data", ""), "date": msg.get("date"),
                        "message_id": msg.get("message_id")})
        elif u.get("message", {}).get("text"):
            m = u["message"]
            out.append({"type": "text", "text": m["text"], "date": m.get("date"), "message_id": m["message_id"],
                        "reply_to": (m.get("reply_to_message") or {}).get("message_id")})
    _save(c)
    return out
