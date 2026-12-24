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

## Redaktions-Ablauf (sofort per API-Auslöser, sonst stündlich 7–22 Uhr)
Start: `reply.yml` reiht das Telegram-Feedback ein, committet und startet „Bitey Redaktion“ sofort über den
API-Auslöser (Secret `CLAUDE_REDAKTION_TOKEN`, Aufgaben-ID in `state/redaktion.json`). Ohne Token oder bei
Fehlschlag holt der stündliche Lauf den Eintrag ab. Frist bis zur automatischen Pipeline: erwarteter
Claude-Start + 45 Min. (`pipeline/redaktion.deadline`).
1. `state/redaktion_queue.json`: Einträge mit `status: open` nehmen, auf `in_progress` setzen (`claimed_at`),
   committen, pushen. Steht der Eintrag nach `git pull --rebase` schon auf `in_progress` (andere Sitzung): Finger weg.
2. Feedback verstehen; letzte Version herunterladen (Release-Asset) und Standbilder/Ton prüfen.
3. Ursache im Code/Prompt/Regelwerk beheben; Lektion in `state/lernen/lektionen.md` ergänzen
   (eine Zeile: Datum, Symptom, Regel). Bei Text-Feedback zusätzlich `editor_lessons.json`.
4. Skript als `explain_script_vN.json`/`script_vN.json` anpassen (DE und EN identisch im Aufbau) oder neu
   erzeugen lassen; `feedback_pending_<kind>.json` schreiben (`auto_approve` aus `fallback_fb` übernehmen,
   `redaktion_note`: 1–3 Sätze für Tobias – Ursache und was geändert wurde; die Produktion schickt das beim
   Start an Telegram); `.github/produce-now` anstoßen.
5. Lauf abwarten, Ergebnis prüfen: Sprechende/Ende, Lesezeit der Grafiken, Überlagerungen, Untertitel.
   Erst wenn alles passt, Eintrag auf `done` setzen (mit kurzer Notiz). Sonst nachbessern.
6. Nachträge: Antworten von Tobias, während ein Eintrag offen/in Arbeit ist, landen in `nachtraege` des Eintrags
   (nicht als neues Feedback). Vor jeder neuen Version und vor `done`: `git pull`, ungelesene Nachträge
   (`gelesen: false`) einarbeiten und auf `gelesen: true` setzen.
7. Ist das Video inzwischen freigegeben (`status: approved` in production*.json): nicht weiter produzieren,
   Eintrag mit Notiz auf `done`.
8. Keine offenen Einträge → sofort beenden, nichts committen.

## Qualitätsmaßstab (Lernsession pflegt diese Liste)
Siehe `state/lernen/maßstab.md`.
