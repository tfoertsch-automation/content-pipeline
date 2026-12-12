# KEV – Security-News-Pipeline

Faceless Security-Shorts (DE/EN) mit dem Maskottchen **KEV**, dem Robo-Bug.
Läuft komplett über GitHub Actions; du gibst nur per E-Mail frei.

## Ablauf (Etappe 1)

| Zeit (Berlin) | Was passiert |
|---|---|
| 05:00 | `research.yml`: KEV-Katalog, CISA-Advisories, heise, BSI, BleepingComputer, The Hacker News, SecurityWeek abrufen, mit EPSS/CVSS gewichten, Gemini wählt 4 Themen → Mail an dich |
| 05:15–10:00 | `reply.yml` prüft alle 15 Min. dein Postfach. Antwort `2` (optional mit Hinweis) oder `nix` |

Ergebnisse landen in `state/JJJJ-MM-TT/` (Kandidaten, Themen, Auswahl), der letzte Lauf in `state/status/`.

## Sofort starten

Im Tab **Actions** → Workflow wählen → **Run workflow**. (Oder die Datei `.github/run-now` ändern.)

## Secrets (Settings → Secrets and variables → Actions)

`GEMINI_API_KEY`, `GMX_USER`, `GMX_PASSWORD`

## Etappe 2: Video

Nach deiner Themenwahl startet automatisch `produce`: Quelltexte holen → Skript (DE) → Hook-Kritik (max. 2 Runden)
→ Faktencheck gegen die Quellen → englische Fassung → Stimme (Gemini-TTS „Charon“, ruhig und natürlich; Wortzeiten per Whisper-Abgleich; Ersatz: edge-tts) → Rendering
(KEV-Animation, Keyword-Karten, Wort-Untertitel, 1080×1920) → GitHub-Release mit voller Auflösung → Freigabe-Mail
mit Vorschauen. Antwort `ok` = freigegeben, alles andere = Änderungswunsch → neue Version (max. 5 pro Tag).

Manuell starten: Datei `.github/produce-now` ändern. Lokaler Render-Test: `python tests/render_smoke.py`.

## Nächste Etappen

3. Upload über Scheduler, Wochenrückblick
4. YouTube-Zahlen zurück in die Hook-Auswahl
