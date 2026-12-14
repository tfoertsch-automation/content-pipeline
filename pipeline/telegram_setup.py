"""Einmalige Einrichtung: Chat-ID aus der ersten Nachricht an den Bot lernen und Testnachricht schicken."""
import sys

from . import telegram


def main() -> int:
    if not telegram._token():
        print("Secret TELEGRAM_BOT_TOKEN fehlt.")
        return 1
    me = telegram._call("getMe")
    print("Bot:", "@" + me.get("username", "?"))
    telegram.updates()
    if not telegram.enabled():
        print("Noch keine Nachricht an den Bot gefunden – bitte dem Bot 'Hallo' schreiben und erneut starten.")
        return 1
    telegram.send("✅ <b>KEV-Pipeline verbunden.</b>\n\nAb jetzt kommen hier:\n• deine Videos zur Freigabe "
                  "(mit ✅ Freigeben / ✏️ Ändern)\n• Bestätigungen und Fehler\n• die Erinnerung um 12 Uhr\n\n"
                  "Das Security Briefing mit der Themenwahl kommt weiter per Mail.")
    print("Verbunden, Testnachricht gesendet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
