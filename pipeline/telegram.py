"""Telegram-Bot: Benachrichtigungen, Videos zur Freigabe mit Knöpfen, Antworten abholen.

Nur Standardbibliothek (läuft auch im Antwort-Workflow ohne Setup). Ohne Server: Klicks und Nachrichten werden
bei jeder Antwortprüfung per getUpdates abgeholt. Token kommt aus dem Secret TELEGRAM_BOT_TOKEN, die Chat-ID
wird beim ersten Kontakt aus der ersten Nachricht an den Bot gelernt (state/telegram.json)."""
from __future__ import annotations

import json
import urllib.error
import re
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
    last = None
    for attempt in range(5):  # kurze Netzwerkaussetzer (Connection reset, 429, 5xx) abfangen statt auf Mail auszuweichen
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            try:
                data = json.loads(e.read())
            except Exception:  # noqa: BLE001
                data = {"ok": False, "description": f"HTTP {e.code}"}
            if e.code == 429 or e.code >= 500:
                last = data.get("description")
                time.sleep(min(30, (data.get("parameters") or {}).get("retry_after") or 2 * (attempt + 1)))
                continue
            if e.code == 400 and "parse entities" in str(data.get("description")) and params and params.get("parse_mode"):
                params = {k: v for k, v in params.items() if k != "parse_mode"}  # kaputtes HTML -> als Klartext senden
                params = {k: (re.sub(r"<[^>]+>", "", v) if k in ("text", "caption") else v) for k, v in params.items()}
                return _call(method, params, files, timeout)
            break
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(_redact(f"Telegram {method}: {last}")) from None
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


def _probe(path: Path) -> dict:
    import subprocess
    import shutil
    if not shutil.which("ffprobe"):  # Läufer ohne ffmpeg: unsere Videos sind immer 1080x1920 (Hochkant)
        return {"width": 1080, "height": 1920}
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=duration", "-of", "json", str(path)], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        st = d["streams"][0]
        return {"width": int(st["width"]), "height": int(st["height"]), "duration": round(float(d["format"]["duration"]))}
    except Exception:  # noqa: BLE001
        return {}


def _thumb(path: Path, meta: dict) -> bytes | None:
    """Vorschaubild im richtigen Seitenverhältnis (max. 320 px), damit Telegram nichts verzerrt."""
    import shutil
    import subprocess
    import tempfile
    if not meta or not shutil.which("ffmpeg"):
        return None
    w, h = (180, 320) if meta["height"] >= meta["width"] else (320, 180)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "t.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1", "-i", str(path), "-frames:v", "1",
                        "-vf", f"scale={w}:{h}", "-q:v", "4", str(out)], capture_output=True)
        return out.read_bytes() if out.exists() and out.stat().st_size < 200_000 else None


def send_file(path: Path, caption: str = "", kind: str = "video", buttons=None, ref: dict | None = None,
              name: str | None = None) -> int:
    method, field, mime = {"video": ("sendVideo", "video", "video/mp4"), "photo": ("sendPhoto", "photo", "image/jpeg"),
                           "document": ("sendDocument", "document", "application/octet-stream")}[kind]
    params = {"chat_id": chat_id(), "caption": caption[:1000], "parse_mode": "HTML", **_kb(buttons)}
    files = {field: (name or path.name, path.read_bytes(), mime)}
    meta = {}
    if kind == "video":
        meta = _probe(path)  # Breite/Höhe/Dauer mitschicken: ohne diese Angaben zeigt Telegram Hochkant-Videos oft verzerrt
        params.update(supports_streaming="true", **{k: str(v) for k, v in meta.items()})
        th = _thumb(path, meta)
        if th:
            files["thumbnail"] = ("thumb.jpg", th, "image/jpeg")
    res = _call(method, params, files=files, timeout=180)
    if kind == "video":
        res = _watch_video(res, meta, path, caption, ref, name)
    _remember(res["message_id"], ref)
    return res["message_id"]


def _watch_video(res: dict, meta: dict, path: Path, caption: str, ref, name) -> dict:
    """Video-Wächter: prüft, ob Telegram das Video im richtigen Format angenommen hat (Hochkant 9:16, volle Auflösung).
    Sonst wird es zusätzlich verlustfrei als Datei nachgeschickt – die Datei ist dann die Upload-Vorlage."""
    v = res.get("video") or {}
    w, h = v.get("width") or 0, v.get("height") or 0
    ok = bool(w and h) and (not meta or (abs(w / h - meta["width"] / meta["height"]) < 0.02 and h >= 0.9 * meta["height"]))
    if ok:
        return res
    print(f"Video-Wächter: Telegram meldet {w}x{h}, erwartet {meta.get('width')}x{meta.get('height')} – sende als Datei nach")
    try:
        send(f"⚠️ Video-Wächter: Telegram hat das Video als {w}×{h} statt {meta.get('width')}×{meta.get('height')} "
             "angenommen (kann verzerrt aussehen). Unverändertes Original folgt als Datei – bitte <b>die Datei</b> "
             "hochladen.", ref=ref)
        doc = _call("sendDocument", {"chat_id": chat_id(), "caption": caption[:1000], "parse_mode": "HTML"},
                    files={"document": (name or path.name, path.read_bytes(), "video/mp4")}, timeout=180)
        _remember(doc["message_id"], ref)
    except Exception as e:  # noqa: BLE001
        print("Video-Wächter: Nachsenden fehlgeschlagen:", e)
    return res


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
