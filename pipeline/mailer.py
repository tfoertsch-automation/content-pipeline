"""Mails über GMX senden (SMTP) und Antworten lesen (IMAP)."""
from __future__ import annotations

import email
import imaplib
import os
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

SMTP_HOST, SMTP_PORT = "mail.gmx.net", 587
IMAP_HOST, IMAP_PORT = "imap.gmx.net", 993


def _creds() -> tuple[str, str]:
    u = os.environ.get("GMX_USER", "").strip()
    p = os.environ.get("GMX_PASSWORD", "")
    if not u or not p:
        raise RuntimeError("Secrets GMX_USER / GMX_PASSWORD fehlen")
    return u, p


def send_html(subject: str, html: str, text: str, to: str | None = None,
              attachments: list[tuple[str, str]] | None = None) -> str:
    if os.environ.get("MAIL_DRY_RUN") == "1":  # Testlauf: nichts senden, nur ablegen
        import pathlib
        import re as _re
        outbox = pathlib.Path(__file__).resolve().parent.parent / "state" / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        name = _re.sub(r"[^A-Za-z0-9_-]+", "_", subject)[:80] + ".html"
        (outbox / name).write_text(html)
        print("MAIL_DRY_RUN: nicht gesendet:", subject)
        return "dry-run"
    user, pw = _creds()
    msg = EmailMessage()
    msg["From"] = f"Bitey Pipeline <{user}>"
    msg["To"] = to or os.environ.get("MAIL_TO", user)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg_id = make_msgid(domain="kev-pipeline.local")
    msg["Message-ID"] = msg_id
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    for path, mime in attachments or []:
        import pathlib
        p = pathlib.Path(path)
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=60) as s:
        s.starttls()
        s.login(user, pw)
        s.send_message(msg)
    return msg_id


def _decode(v: str | None) -> str:
    return str(make_header(decode_header(v or "")))


def _html_to_text(h: str) -> str:
    import html as _h
    import re
    h = re.sub(r"(?is)<(head|style|script)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?is)<blockquote.*", "\n> ", h)  # zitierter Teil abschneiden
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    return _h.unescape(h)


def _body_text(msg: email.message.Message) -> str:
    plain, html = None, None
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        if part.get_filename():
            continue
        ctype = part.get_content_type()
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        text = payload.decode(part.get_content_charset() or "utf-8", "replace")
        if ctype == "text/plain" and plain is None:
            plain = text
        elif ctype == "text/html" and html is None:
            html = text
    if plain and plain.strip():
        return plain
    return _html_to_text(html or "")


def find_replies(token: str, since_days: int = 2) -> list[dict]:
    """Sucht Antworten, deren Betreff das Tages-Token enthält (z. B. [KEV-2026-12-12])."""
    import datetime as dt
    user, pw = _creds()
    since = (dt.date.today() - dt.timedelta(days=since_days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT) as m:
        m.login(user, pw)
        m.select("INBOX", readonly=True)
        typ, data = m.uid("SEARCH", None, "SINCE", since)
        for uid in (data[0] or b"").split()[-300:]:
            try:
                # erst nur den Betreff holen (schnell), Mails können zwischendurch gelöscht werden
                typ, raw = m.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
                part = next((x for x in (raw or []) if isinstance(x, tuple)), None)
                if not part:
                    continue
                subj = _decode(email.message_from_bytes(part[1]).get("Subject"))
                if token not in subj or not subj.lower().lstrip().startswith(("re:", "aw:", "antw:")):
                    continue
                typ, raw = m.uid("FETCH", uid, "(BODY.PEEK[])")
                part = next((x for x in (raw or []) if isinstance(x, tuple)), None)
                if not part:
                    continue
                msg = email.message_from_bytes(part[1])
            except (imaplib.IMAP4.error, OSError, ValueError) as e:
                print("Mail übersprungen:", type(e).__name__)
                continue
            out.append({"subject": subj, "from": _decode(msg.get("From")),
                        "date": msg.get("Date"), "body": _body_text(msg)})
    return out
