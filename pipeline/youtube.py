"""YouTube-Anbindung (Stufe 2): einmalige Berechtigung je Kanal, Kanal-Check, Upload.

Nur Standardbibliothek. Zugangsdaten: Secret YOUTUBE_CLIENT_JSON (OAuth-Client "Desktop-App").
Die Refresh-Tokens liegen verschlüsselt in state/youtube.enc (Schlüssel aus dem Client-Secret abgeleitet).
Upload ist gesperrt, bis das Audit durch ist (Repo-Variable YT_UPLOAD=1), sonst würde YouTube die Videos
dauerhaft auf "privat" sperren."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import os
import urllib.parse
import urllib.request
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
ENC = STATE / "youtube.enc"
REDIRECT = "http://127.0.0.1:8765"
CLIENT_ID_FILE = Path(__file__).resolve().parent.parent / "state" / "youtube_client_id.txt"  # öffentlich, kein Geheimnis
CLIENT_ID_RE = re.compile(r"\b\d{6,}-[a-z0-9]+\.apps\.googleusercontent\.com\b")
SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/yt-analytics.readonly")


def _client() -> dict:
    raw = os.environ.get("YOUTUBE_CLIENT_JSON", "")
    if not raw:
        raise RuntimeError("Secret YOUTUBE_CLIENT_JSON fehlt")
    raw = raw.strip().lstrip("\ufeff")
    if "{" in raw and "}" in raw:  # z. B. mit Dateiname, Anführungszeichen oder Text drumherum eingefügt
        raw = raw[raw.index("{"):raw.rindex("}") + 1]
    if raw.startswith("GOCSPX-") or ("{" not in raw and len(raw) < 80):  # nur das Client-Secret hinterlegt
        cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip() or (
            CLIENT_ID_FILE.read_text().strip() if CLIENT_ID_FILE.exists() else "")
        if not cid:
            raise RuntimeError("Im Secret steht nur das Client-Secret. Bitte die Client-ID "
                               "(…apps.googleusercontent.com) aus Google Cloud hier im Bot schicken, dann /youtube")
        return {"client_id": cid, "client_secret": raw}
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        kind = "leer" if not raw else ("kein JSON – beginnt nicht mit {" if "{" not in raw else "unvollständiges JSON")
        raise RuntimeError(f"Secret YOUTUBE_CLIENT_JSON ist {kind} (Länge {len(raw)})") from None
    return d.get("installed") or d.get("web") or d


def _key() -> bytes:
    return hashlib.sha256(("bitey-yt|" + _client()["client_secret"]).encode()).digest()


def _xor(data: bytes, nonce: bytes) -> bytes:
    out, k = bytearray(), _key()
    for i in range(0, len(data), 32):
        block = hmac.new(k, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
        out += bytes(a ^ b for a, b in zip(data[i:i + 32], block))
    return bytes(out)


def _load() -> dict:
    if not ENC.exists():
        return {}
    raw = base64.b64decode(ENC.read_text())
    nonce, tag, body = raw[:16], raw[16:48], raw[48:]
    if not hmac.compare_digest(tag, hmac.new(_key(), nonce + body, hashlib.sha256).digest()):
        raise RuntimeError("youtube.enc beschädigt oder falscher Schlüssel")
    return json.loads(_xor(body, nonce))


def _save(d: dict) -> None:
    nonce = os.urandom(16)
    body = _xor(json.dumps(d).encode(), nonce)
    tag = hmac.new(_key(), nonce + body, hashlib.sha256).digest()
    ENC.write_text(base64.b64encode(nonce + tag + body).decode())


def _post(url: str, data: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Google: HTTP {e.code} {e.read()[:200]!r}") from None


def auth_url(lang: str) -> str:
    c = _client()
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent select_account", "state": f"bitey-{lang}"})


_REDIR_RE = re.compile(r"(?:https?://)?(?:127\.0\.0\.1|localhost):8765\S*code=\S+")

WRONG_LINK_HINT = ("⚠️ Das ist noch der Google-Link, nicht die Rücksprung-Adresse. Bitte so: Link in <b>Safari</b> öffnen "
                   "(in Telegram lange drücken → „In Safari öffnen“), zustimmen, bis „Safari kann die Seite nicht öffnen“ "
                   "erscheint. Dann <b>oben bzw. unten auf die Adresszeile tippen</b> – dort steht jetzt "
                   "127.0.0.1:8765/?state=…&code=… – alles markieren, kopieren und hier schicken.")


def is_redirect(text: str) -> bool:
    return bool(_REDIR_RE.search(text))


def handle_redirect(text: str) -> str:
    """URL aus der Adresszeile (nach der Freigabe) -> Tokens speichern, Kanal prüfen. Gibt Meldung zurück."""
    t = _REDIR_RE.search(text).group(0) if _REDIR_RE.search(text) else text.strip()
    if not t.startswith("http"):
        t = "http://" + t
    q = urllib.parse.parse_qs(urllib.parse.urlparse(t).query)
    if "error" in q:
        return f"Google meldet: {q['error'][0]}"
    code, state = q.get("code", [""])[0], q.get("state", [""])[0]
    lang = state.replace("bitey-", "") if state.startswith("bitey-") else "?"
    c = _client()
    tok = _post("https://oauth2.googleapis.com/token", {"code": code, "client_id": c["client_id"],
                "client_secret": c["client_secret"], "redirect_uri": REDIRECT, "grant_type": "authorization_code"})
    if not tok.get("refresh_token"):
        return "Kein Refresh-Token erhalten – bitte den Link nochmal öffnen und erneut zustimmen."
    ch = _channel(tok["access_token"])
    d = _load()
    d[lang] = {"refresh_token": tok["refresh_token"], "channel_id": ch.get("id"), "title": ch.get("title")}
    _save(d)
    return f"✅ Kanal verbunden ({lang.upper()}): <b>{ch.get('title', '?')}</b>"


def _channel(access: str) -> dict:
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                                 headers={"Authorization": f"Bearer {access}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        items = json.loads(r.read()).get("items", [])
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]} if items else {}


def connected() -> dict:
    try:
        return {k: v.get("title") for k, v in _load().items()}
    except Exception:  # noqa: BLE001
        return {}


def access_token(lang: str) -> str:
    d, c = _load()[lang], _client()
    return _post("https://oauth2.googleapis.com/token", {"client_id": c["client_id"], "client_secret": c["client_secret"],
                 "refresh_token": d["refresh_token"], "grant_type": "refresh_token"})["access_token"]


def upload(lang: str, mp4: Path, title: str, description: str, tags: list[str], publish_at: str | None = None) -> str:
    """Lädt hoch (nur wenn YT_UPLOAD=1, also nach bestandenem Audit). Gibt die Video-ID zurück."""
    if os.environ.get("YT_UPLOAD") != "1":
        raise RuntimeError("Upload noch gesperrt (Audit ausstehend)")
    status = {"privacyStatus": "private", "publishAt": publish_at, "selfDeclaredMadeForKids": False,
              "containsSyntheticMedia": True} if publish_at else {"privacyStatus": "public",
                                                                  "selfDeclaredMadeForKids": False,
                                                                  "containsSyntheticMedia": True}
    meta = {"snippet": {"title": title[:100], "description": description[:4900], "tags": [t.lstrip("#") for t in tags][:15],
                        "categoryId": "28", "defaultLanguage": lang, "defaultAudioLanguage": lang}, "status": status}
    boundary = "bitey" + os.urandom(8).hex()
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{boundary}\r\nContent-Type: video/mp4\r\n\r\n").encode() + mp4.read_bytes() + f"\r\n--{boundary}--".encode()
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=multipart&part=snippet,status", data=body,
        headers={"Authorization": f"Bearer {access_token(lang)}", "Content-Type": f"multipart/related; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["id"]
