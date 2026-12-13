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

## Erklärvideos „KEV erklärt“

Jeden Tag zusätzlich ein Erklärvideo (75–95 s, eigene Akzentfarbe Cyan, Bausteine Ablauf/Vergleich/Liste).
Im Morgen-Briefing stehen drei Vorschläge: **A** und **B** aus der Themenliste (`pipeline/explainers.py`),
**C** passend zur Tagesmeldung. Antwort z. B. `2 B` (Thema 2 + Erklärvideo B), `2` (= A), `2 ohne`, `B` (nur Erklärvideo).
Freigabe läuft über eine eigene Mail mit `[KEV-ERKL-…]` im Betreff.

## Etappe 2: Video

Nach deiner Themenwahl startet automatisch `produce`: Quelltexte holen → Skript (DE) → Hook-Kritik (max. 2 Runden)
→ Faktencheck gegen die Quellen → englische Fassung → Stimme (Gemini-TTS „Charon“, ruhig und natürlich; Wortzeiten per Whisper-Abgleich; Ersatz: edge-tts) → Rendering
(KEV-Animation, Keyword-Karten, Wort-Untertitel, 1080×1920) → GitHub-Release mit voller Auflösung → Freigabe-Mail
mit Vorschauen. Antwort `ok` = freigegeben, alles andere = Änderungswunsch → neue Version (max. 5 pro Tag).

Manuell starten: Datei `.github/produce-now` ändern. Lokaler Render-Test: `python tests/render_smoke.py`.

## Nächste Etappen

3. Upload über Scheduler, Wochenrückblick
4. YouTube-Zahlen zurück in die Hook-Auswahl

## GitHub-Minuten (privates Repo, 2.000/Monat)

Ein Briefing-Lauf pro Tag, Postfach-Prüfung 15×/Tag ohne Setup (1 Minute je Lauf), DE/EN werden parallel gerendert,
Schrift liegt im Repo (kein apt). Grob: ~1.300 Minuten/Monat bei 2 Videos/Tag.


## Agenten-Kette

| Agent | Datei | Aufgabe |
|---|---|---|
| Ideen-Agent | `research.py`, `sources.py` | CISA KEV, News-Feeds, EPSS/CVSS, Community-Interesse (Reddit, Hacker News) → Morgen-Briefing |
| Skript-Agent | `script_agent.py` | schreibt das Skript aus Quellen (Threat / Erklärvideo) |
| Redakteur | `script_agent.critique` | Verständlichkeit, Pflicht-Szenen, Länge |
| Viralitäts-Experte | `virality.py` | Score 0–100, Hook-Varianten, Absprung-Risiken; verhandelt mit dem Skript-Agenten bis ≥ 75 |
| Faktenprüfer | `script_agent.fact_check` | jede Aussage gegen die Quellen |
| Marken-Wächter | `brand.py` | fester Abschluss „– KEV“, Titel-Signatur, Pflicht-Hashtags, kurze Einblendungen, KEV groß in Szene 1 |
| Stimme | `tts.py` | Gemini TTS „Charon“, Wortzeiten auf Stimmeinsatz, Artefakte am Ende entfernt |
| Animation/Schnitt | `render.py` | Grafiken, Maskottchen, Untertitel |
| Video-Prüfer | `qa.py` | prüft das fertige Video: Ton am Ende, Sync, Lautheit, Schwarzbild, Standbilder per KI; repariert Ton selbst |
| Du | Mail | Freigabe oder Änderungswunsch |
