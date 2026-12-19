"""Eine Stelle für alle Benachrichtigungen nach dem Briefing: Telegram, sonst Mail (Rückfall)."""
from __future__ import annotations

import html as _html
import re

from . import mailer, telegram


def tg_html(s: str) -> str:
    """Mail-HTML grob in Telegram-HTML (b, i, a, code) umwandeln."""
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"</?(div|p|ul|table|tr|span)[^>]*>", "\n", s)
    s = re.sub(r"<li[^>]*>", "• ", s)
    s = re.sub(r"</(li|td)>", "\n", s)
    s = re.sub(r"<(?!/?(b|i|a|code)\b)[^>]+>", "", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def send(subject: str, html: str, text: str, buttons=None, ref: dict | None = None, important: bool = False) -> str:
    """Gibt den genutzten Kanal zurück. Mail nur ohne Telegram – oder bei wichtigen Meldungen (important=True),
    wenn Telegram trotz mehrerer Versuche nicht erreichbar ist. Bestätigungen gehen nie per Mail."""
    if telegram.enabled():
        try:
            telegram.send(f"<b>{_html.escape(subject)}</b>\n\n{tg_html(html)}", buttons=buttons, ref=ref)
            return "telegram"
        except Exception as e:  # noqa: BLE001
            if not important:
                print("Telegram nicht erreichbar, Bestätigung entfällt (keine Mail):", e)
                return "none"
            print("Telegram fehlgeschlagen, wichtige Meldung per Mail:", e)
    mailer.send_html(subject, f'<div style="font-family:Arial,sans-serif">{html}</div>', text)
    return "mail"
