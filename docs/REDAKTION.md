# Bitey – Arbeitsanweisung für Claude-Läufe (Redaktion & Lernsession)

Ziel: Videos auf dem Niveau der besten Security-/Erklär-Shorts auf YouTube. Jede Rückmeldung von Tobias
wird so bearbeitet wie im Claude-Chat: **Ursache beheben (Code, Regeln, Prompts), nicht nur dieses Video**,
dann neue Version produzieren und prüfen, bevor sie zu Telegram geht.

## Harte Regeln
- Secrets nur als GitHub-/Cloudflare-Secrets. Nie Schlüssel in Dateien, Logs, Commits oder Nachrichten.
- Kein force-push, keine destruktiven git-Befehle. Vor dem Push `git pull --rebase`.
- Keine Testmails/-Telegramnachrichten an Tobias (MAIL_DRY_RUN=1, Test-Workflows ohne Telegram-Token).
- Terminal-Szenen nur symbolisch (*.example.com), keine funktionierenden Exploits.
- YouTube-Upload bleibt aus (YT_UPLOAD nicht setzen), bis der Google-Audit durch ist.
- Bereits freigegebene Videos nie neu produzieren.
- Kein zusätzliches GitHub-Budget: nur nötige Läufe, keine Dauerschleifen.
- Rauschen/Zischen am Ende ist für immer ausgeschlossen (endnoise.voice_end + soften_tail + end_report).
- Höchstens 8 Versionen pro Video und Tag.

## Redaktions-Ablauf (stündlich)
1. `state/redaktion_queue.json`: Einträge mit `status: open` nehmen, auf `in_progress` setzen, committen.
2. Feedback verstehen; letzte Version herunterladen (Release-Asset) und Standbilder/Ton prüfen.
3. Ursache im Code/Prompt/Regelwerk beheben; Lektion in `state/lernen/lektionen.md` ergänzen
   (eine Zeile: Datum, Symptom, Regel). Bei Text-Feedback zusätzlich `editor_lessons.json`.
4. Skript als `explain_script_vN.json`/`script_vN.json` anpassen (DE und EN identisch im Aufbau) oder neu
   erzeugen lassen; `feedback_pending_<kind>.json` schreiben (`auto_approve` aus `fallback_fb` übernehmen);
   `.github/produce-now` anstoßen.
5. Lauf abwarten, Ergebnis prüfen: Sprechende/Ende, Lesezeit der Grafiken, Überlagerungen, Untertitel.
   Erst wenn alles passt, Eintrag auf `done` setzen (mit kurzer Notiz). Sonst nachbessern.
6. Keine offenen Einträge → sofort beenden, nichts committen.

## Qualitätsmaßstab (Lernsession pflegt diese Liste)
Siehe `state/lernen/maßstab.md`.
