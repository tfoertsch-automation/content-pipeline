"""Schickt die beiden Berechtigungs-Links (DE/EN) per Telegram."""
from . import telegram, youtube


def main() -> int:
    have = youtube.connected()
    import html
    telegram.send("🔐 <b>YouTube verbinden</b> (einmalig je Kanal, mit biteysecurity@gmail.com)\n\n"
                  "1. Den grauen Link in der nächsten Nachricht <b>antippen</b> – damit ist er kopiert.\n"
                  "2. <b>Safari</b> öffnen, Link in die Adresszeile einfügen, Öffnen.\n"
                  "3. Anmelden → passenden Kanal wählen → „Erweitert“ → „Zu Bitey Upload wechseln“ → alles erlauben → Weiter.\n"
                  "4. Safari meldet „Seite kann nicht geöffnet werden“ – richtig so. <b>Auf die Adresszeile tippen</b>, "
                  "die Adresse (127.0.0.1:8765/…code=…) komplett kopieren und hier schicken.\n\n"
                  "⏱ Ich warte 12 Minuten.")
    for lang, name in (("de", "🇩🇪 Bitey – Security erklärt"), ("en", "🇬🇧 Bitey – Bug Security of the Day")):
        if lang in have:
            telegram.send(f"{name}: verbunden ✅ ({html.escape(str(have[lang]))})")
        else:
            telegram.send(f"<b>{name}</b>\n<code>{html.escape(youtube.auth_url(lang))}</code>")
    import time
    end = time.time() + 12 * 60
    while time.time() < end and len(youtube.connected()) < 2:
        for u in telegram.updates():
            if u["type"] == "text" and "accounts.google" in u["text"] and not youtube.is_redirect(u["text"]):
                telegram.send(youtube.WRONG_LINK_HINT)
                continue
            if u["type"] == "text" and youtube.is_redirect(u["text"]):
                try:
                    telegram.send(youtube.handle_redirect(u["text"]))
                except Exception as e:  # noqa: BLE001
                    telegram.send(f"⚠️ Verbindung fehlgeschlagen: {str(e)[:200]} – Link bitte nochmal öffnen.")
        time.sleep(5)
    have = youtube.connected()
    telegram.send("🎉 Beide Kanäle verbunden." if len(have) == 2 else f"Stand: verbunden {list(have) or 'keiner'}. "
                  "Für den Rest einfach Claude Bescheid geben.")
    print("Verbunden:", have)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as e:
        telegram.send(f"⚠️ YouTube verbinden geht gerade nicht: {str(e)[:200]}")
        raise
