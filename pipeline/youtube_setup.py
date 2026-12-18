"""Schickt die beiden Berechtigungs-Links (DE/EN) per Telegram."""
from . import telegram, youtube


def main() -> int:
    have = youtube.connected()
    msg = ["🔐 <b>YouTube verbinden</b> (einmalig je Kanal, mit biteysecurity@gmail.com)\n",
           "1. Link öffnen → Konto wählen → <b>den passenden Kanal</b> auswählen",
           "2. Warnung „Google hat diese App nicht überprüft“ → <i>Erweitert</i> → <i>Zu Bitey Upload wechseln</i> → alles erlauben",
           "3. Danach zeigt der Browser einen Fehler (127.0.0.1) – das ist richtig. Die <b>komplette Adresse</b> aus der "
           "Adresszeile kopieren und hier als Nachricht schicken.\n"]
    for lang, name in (("de", "🇩🇪 Bitey – Security erklärt"), ("en", "🇬🇧 Bitey – Bug Security of the Day")):
        state = f"verbunden: {have[lang]}" if lang in have else f'<a href="{youtube.auth_url(lang)}">Link für {name}</a>'
        msg.append(f"{name}: {state}")
    msg.append("\n⏱ Ich warte 12 Minuten auf deine Adressen (der Code darin gilt nur kurz).")
    telegram.send("\n".join(msg))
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
