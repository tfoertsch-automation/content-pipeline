"""Skript-Agent, Hook-Kritiker und Faktencheck.

Ablauf: Quelltexte holen -> Skript DE -> Kritik/Überarbeitung (max. 2 Runden)
-> Faktencheck gegen Quelltexte -> ggf. Korrektur -> englische Fassung.
"""
from __future__ import annotations

import html as _html
import json
from pathlib import Path
import re

import requests

from . import brand, llm, virality

UA = {"User-Agent": "Mozilla/5.0 (kev-content-pipeline)"}
DISPLAYS = ["kev", "cve", "alert", "ampel", "shield", "question"]
VISUALS = ("mascot", "terminal", "versions", "mitigations", "flow", "compare", "list", "doors", "analogy")
EXPRESSIONS = ["neutral", "alarm", "relief", "skeptic"]


# ---------------------------------------------------------------- Quelltexte
def fetch_article(url: str, limit: int = 7000) -> str:
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
        h = r.text
    except Exception as e:  # noqa: BLE001
        return f"[nicht abrufbar: {type(e).__name__}]"
    h = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form|noscript)[^>]*>.*?</\1>", " ", h)
    m = re.search(r"(?is)<article[^>]*>(.*?)</article>", h)
    if m:
        h = m.group(1)
    h = re.sub(r"(?i)</(p|div|li|h\d|tr)>|<br\s*/?>", "\n", h)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", h))
    t = "\n".join(l.strip() for l in t.splitlines() if len(l.strip()) > 40)
    return t[:limit]


def _fmt_range(v: dict) -> str:
    base = v.get("version", "")
    if v.get("lessThan"):
        return f"{base} bis vor {v['lessThan']}" if base not in ("", "0") else f"vor {v['lessThan']}"
    if v.get("lessThanOrEqual"):
        return f"{base} bis {v['lessThanOrEqual']}" if base not in ("", "0") else f"bis {v['lessThanOrEqual']}"
    return base


def cve_versions(cve: str) -> str:
    """Betroffene Versionen aus dem offiziellen CVE-Eintrag (vom Hersteller als CNA gepflegt) und der NVD."""
    lines, fixes = [], []
    try:
        r = requests.get(f"https://cveawg.mitre.org/api/cve/{cve}", headers=UA, timeout=25)
        if r.ok:
            cna = r.json().get("containers", {}).get("cna", {})
            for sol in cna.get("solutions", []) + cna.get("workarounds", []):
                fixes += [x.strip() for x in (sol.get("value") or "").splitlines() if x.strip()]
            for a in cna.get("affected", []):
                vers = [_fmt_range(v) for v in a.get("versions", []) if v.get("status", "affected") == "affected"]
                vers = [v for v in vers if v and v not in ("n/a", "unspecified")]
                if vers:
                    lines.append(f"{a.get('vendor', '')} {a.get('product', '')}: " + "; ".join(vers[:12]))
    except Exception:  # noqa: BLE001
        pass
    if not lines:
        try:
            r = requests.get("https://services.nvd.nist.gov/rest/json/cves/2.0", params={"cveId": cve},
                             headers=UA, timeout=25)
            for v in (r.json().get("vulnerabilities") or [])[:1]:
                for conf in v["cve"].get("configurations", []):
                    for node in conf.get("nodes", []):
                        for m in node.get("cpeMatch", []):
                            if not m.get("vulnerable"):
                                continue
                            prod = " ".join(m["criteria"].split(":")[3:5])
                            rng = " ".join(x for x in [
                                f">= {m['versionStartIncluding']}" if m.get("versionStartIncluding") else "",
                                f"< {m['versionEndExcluding']}" if m.get("versionEndExcluding") else "",
                                f"<= {m['versionEndIncluding']}" if m.get("versionEndIncluding") else ""] if x)
                            lines.append(f"{prod} {rng or m['criteria'].split(':')[5]}")
        except Exception:  # noqa: BLE001
            pass
    if not lines and not fixes:
        return ""
    txt = f"Offizieller CVE-Eintrag {cve} – betroffene Versionen:\n" + "\n".join(lines[:20])
    if fixes:
        txt += "\nLösung/Workaround laut Hersteller:\n" + "\n".join(fixes[:12])
    return txt


def gather_sources(topic: dict, candidates: list[dict]) -> list[dict]:
    urls = list(dict.fromkeys(topic.get("sources", [])))
    # passende Kandidaten (gleiche CVE) ergänzen
    for c in candidates:
        same_cve = set(topic.get("cves", [])) & set([c["id"]] + [x for x in (c.get("epss") or {})])
        same_story = set(topic.get("sources", [])) & {n["url"] for n in c.get("news", [])}  # Themen ohne CVE
        if same_cve or same_story:
            urls += [n["url"] for n in c.get("news", [])]
            if c.get("kev"):
                urls.append(c["kev"]["url"])
    urls = [u for u in dict.fromkeys(urls) if u][:7]
    out = []
    for i, u in enumerate(urls, 1):
        snippet = ""
        for c in candidates:
            for n in c.get("news", []):
                if n["url"] == u:
                    snippet = f'{n["title"]}. {n["summary"]}'
            if c.get("kev") and c["kev"]["url"] == u:
                snippet = json.dumps(c["kev"], ensure_ascii=False)
        out.append({"n": i, "url": u, "snippet": snippet, "text": fetch_article(u)})
    for cve in topic.get("cves", [])[:2]:
        txt = cve_versions(cve)
        if txt:
            out.append({"n": len(out) + 1, "url": f"https://www.cve.org/CVERecord?id={cve}",
                        "snippet": "Betroffene Versionen laut Hersteller (CVE-Eintrag)", "text": txt})
    return out


def _src_block(sources: list[dict]) -> str:
    return "\n\n".join(f"[Q{s['n']}] {s['url']}\nKurz: {s['snippet']}\nText: {s['text']}" for s in sources)


# ---------------------------------------------------------------- Prompts
STYLE = """KANAL: "Bitey" – ein Roboter-Käfer erklärt jeden Morgen den wichtigsten Security-Bug des Tages.
ZIELGRUPPE: IT-Admins, Security-Leute, technisch interessierte Entscheider.
TON: knapp, präzise, sachlich mit trockenem Unterton (max. 1 kleiner Gag), nie reißerisch, keine Panikmache,
keine Umgangssprache wie "brennt die Hütte".
FORMAT: Hochkant-Short, 26–34 Sekunden Sprechzeit (kurz = mehr Leute schauen bis zum Ende; eigene Analytics: ≤ 37 s → 47 % angesehen, länger → 41 %). Gesprochen von Bitey in der Ich-Form ("Ich hab da was gefunden …").
ERSTE ÜBERSCHRIFT (keyword von Szene 1): eine Folge oder Frage für den Zuschauer als Mini-Satz, ab der ersten
Sekunde groß im Bild, z. B. "Dein Passwort hilft nicht" (max. 24 Zeichen).
AUFBAU: 1) Hook 2) Was ist passiert 3) So läuft der Angriff (Terminal-Szene) 4) Betroffene Versionen
5) Wie schlimm (KEV/CVSS/aktive Ausnutzung) 6) Gegenmaßnahmen 7) Abschluss: der feste Slogan "Know the bite. Sleep tight." (auch im deutschen Kanal englisch; der Satz davor ist die konkrete Handlungsaufforderung).
ERSTE ÜBERSCHRIFT (keyword von Szene 1): eine Folge für den Zuschauer als Mini-Satz, steht ab der ersten Sekunde
groß im Bild, z. B. "Dein Router ist offen" oder "Dein Backup verrät dich" (max. 24 Zeichen, kein Produktname allein).
HOOK: max. 10 Wörter, nennt Produkt UND konkrete Folge, beginnt NICHT mit Begrüßung oder Floskel
("Hey", "Achtung", "Aufgepasst", "Ich hab da was gefunden"). Muster: "Wer <Produkt> offen im Netz hat, <Folge>."
oder "<Produkt>: Angreifer <tun gerade X> – ohne <Y>." Kein Clickbait, keine Übertreibung.
STIMME/TON: ruhig, sachlich, souverän – schildert die Bedrohungslage wie ein erfahrener Incident-Responder.
PFLICHT-SZENEN (visual):
- genau eine Szene mit "visual": "terminal": zeigt den Angriffsweg SYMBOLISCH als 3–5 Konsolenzeilen in "lines"
  (z. B. "$ send-crafted-request fmg.example.com", "[!] auth: bypassed", "[!] admin cmd executed").
  KEINE funktionsfähigen Exploits, keine echten Payloads, nur Platzhalter-Hosts (*.example.com). Max. 34 Zeichen pro Zeile.
- genau eine Szene mit "visual": "versions": nennt im Text die betroffenen Versionen UND auf welche Version
  aktualisiert werden muss (laut Quellen, Feld "fixed").
  FIX-VERSIONEN VOLLSTÄNDIG: "fixed" listet ALLE Versionen, die laut Quellen den Fix enthalten – auch Updates für
  ältere Versionszweige/Geräte (z. B. "iOS/iPadOS 27.3.1", "iPadOS 26.7.5", "iOS/iPadOS 18.7.13", "iPadOS 17.7.12";
  bei Firmen-Produkten jede gepatchte Hauptversion wie "7.6.9", "7.4.12", "7.2.15"). Gesprochen wird mindestens:
  „Ältere Geräte/Versionen bekommen ein eigenes Update auf …“, wenn es solche gibt. Nichts erfinden: nur, was in
  den Quellen steht. Auch die YouTube-Beschreibung nennt alle Fix-Versionen.
- genau eine Szene mit "visual": "mitigations": nennt im Text die wichtigsten Gegenmaßnahmen (Patch-Version, Workaround) –
  mind. 2 konkrete Schritte, alle eingeblendet UND gesprochen. VORFALL OHNE PATCH FÜR NUTZER (Hack bei einem Dienst,
  Datenleck, Serverfehler): "Kein Update nötig" ist KEINE Maßnahme. Nenne 2–3 Dinge, die Kunden/Zuschauer JETZT selbst tun
  können und die gegen genau die Folgen wirken (z. B. „Mails/Anrufe vom ‚Support‘ ignorieren“ – nach großen Vorfällen
  folgen Betrüger im Namen des Dienstes –, „2FA per App oder Passkey statt SMS“, „Konto und Auszahlungen prüfen“).
- alle anderen Szenen: "visual": "mascot".
DISPLAY-REGELN: "shield" NUR bei Lösung/Entwarnung/Schluss; "alert" bei Angriff/Gefahr; "cve" wenn die CVE gezeigt wird;
"kev" wenn es um aktive Ausnutzung/KEV geht; "ampel" beim Handlungsaufruf; "question" bei Zweifel/Hype.
Expression passend: "alarm" bei Gefahr, "skeptic" bei Zweifel, "relief" nur am Schluss/bei Lösung, sonst "neutral".
CVE-NUMMERN NIE komplett vorlesen (klingt schlecht) – sag "die Lücke" oder nenne nur das Produkt; die Nummer steht auf dem Display.
"Ich hab da was gefunden" höchstens als allerersten Satz, nie mitten im Skript.
REGELN: Nur Fakten aus den QUELLEN. Keine erfundenen Zahlen, Versionen, Opfer, Zitate.
HERKUNFT VON ZAHLEN: Unbestätigte Zahlen (Blockchain-Analysten, Forscher, Medien) immer mit Herkunft sprechen („laut
Analysten rund 80 Millionen Dollar“) und nie dem Unternehmen in den Mund legen; widerspricht das Unternehmen („kleiner
Betrag“), beides nennen. Auch Titel und Beschreibung behaupten nichts, was nur Dritte schätzen.
ZAHLEN: Versionsnummern IMMER als Ziffern mit Punkten schreiben ("7.6.8", "8.0.1 bis 8.0.2"), NIE als Wörter.
CVSS auf Deutsch als "CVSS 9,6", auf Englisch "CVSS 9.6". Auch sonst Zahlen als Ziffern.VERSTÄNDLICH FÜR ALLE (Pflicht): Auch jemand ohne IT-Vorwissen muss verstehen, WAS betroffen ist und WAS passieren
kann. Produkt beim ersten Nennen in 3–6 Wörtern einordnen ("FortiGate – die Firewall vieler Firmen"). Fachwörter
vermeiden oder sofort übersetzen ("Remote Code Execution – Angreifer können fremden Code auf dem Gerät starten").
Du-Form, eine Idee pro Satz, konkrete Folgen statt Fachjargon. Versionen, CVE und CVSS bleiben exakt.
HOOK: Thema in den ersten 2 Sekunden klar, an "dich" gerichtet, mit einem Widerspruch oder einer konkreten Folge, die
neugierig macht. Kein "Heute geht es um", kein "Hey Leute".
"""

SCHEMA = """{
 "title": "YouTube-Titel max. 52 Zeichen, vollständiger Satz (die Signatur „| Bitey“ hängt das System an)",
 "scenes": [
   {"text": "gesprochener Text dieser Szene (1–2 kurze Sätze)",
    "keyword": "Überschrift oben: vollständige kurze Überschrift (1–4 Wörter, max. 24 Zeichen), nie ein Halbsatz",
    "beat_keywords": ["nur bei visual=mascot: für JEDEN weiteren Satz/Halbsatz der Szene ein neues Stichwort (1–3 Wörter, max. 24 Zeichen, steht im Satz), z. B. 'iOS 27.3.1', 'Trojaner' – sorgt für einen Bildwechsel alle 2–3 s"],
    "visual": "mascot|terminal|versions|mitigations",
    "lines": ["nur bei terminal: 3–5 symbolische Konsolenzeilen"],
    "display": "kev|cve|alert|ampel|shield|question",
    "expression": "neutral|alarm|relief|skeptic",
    "src": [1]}
 ],
 "cve": "CVE-… oder leer", "cvss": "z. B. 9.8 oder leer", "ampel": "rot|gelb|gruen",
 "affected": ["betroffene Produkte/Versionen laut Quellen, max. 4 Einträge à 30 Zeichen, z. B. 'FortiManager 7.6.0–7.6.2'"],
 "fixed": ["ALLE Versionen mit Fix laut Hersteller inkl. älterer Zweige, max. 6 Einträge à 30 Zeichen, z. B. 'FortiManager 7.6.9+', 'FortiManager 7.4.12+'"],
 "mitigations": ["Gegenmaßnahmen, max. 4 Einträge à 30 Zeichen, z. B. 'Update auf 7.6.9 / 8.0.3', 'Admin-GUI nicht ins Internet'"],
 "description": "YouTube-Beschreibung, 2–3 Sätze + Hinweis 'Quellen:'",
 "hashtags": ["#cybersecurity", "..."]
}"""


STYLE_EXPLAIN = """FORMAT: "Bitey erklärt" – Bitey, ein Roboter-Käfer, erklärt ein Security-Thema so, dass es JEDER versteht.
ZIELGRUPPE: Menschen OHNE IT-Vorwissen (Oma, Nachbar, 13-Jährige). Profis dürfen trotzdem etwas lernen.
13-JÄHRIGEN-TEST: Eine aufgeweckte 13-Jährige muss jeden Satz beim ERSTEN Hören verstehen. Wenn nicht: umschreiben.
SPRACHE (Lesbarkeit ca. Klasse 8, Hook ca. Klasse 6):
- Du-Form. Alltagswörter statt Fachwörter. Ein Fachwort nur, wenn es wirklich nötig ist – dann sofort in einfachen
  Worten erklären ("Arbeitsspeicher – das Kurzzeitgedächtnis des Computers").
- Eine Idee pro Satz, aktive Sprache, konkrete Dinge statt abstrakter Begriffe. Satzlängen variieren (kurz, mittel,
  ab und zu länger) – aber nie verschachtelt.
- Lieber ein KONKRETES BEISPIEL, das man sich vorstellen kann ("Du klickst auf einen Link in einer SMS …"), als eine
  Definition.
- Keine Floskeln, kein "Es ist nicht X, sondern Y" ohne konkreten Inhalt, keine Übertreibungen, keine Panikmache.
VERGLEICHE (sehr wichtig):
- Höchstens EIN Vergleich pro Video, und nur wenn ALLE fünf Punkte stimmen: (1) das Thema ist wirklich abstrakt,
  (2) der Vergleich macht es leichter (nicht nur hübscher), (3) er ist kürzer als die direkte Erklärung, (4) er ist
  fachlich so genau, dass er nicht in die Irre führt, (5) er klingt laut gesprochen natürlich.
- Nur Dinge, die JEDER aus dem eigenen Alltag kennt: Haustür und Schlüssel, Briefkasten und Post, Auto, Supermarkt,
  Handy, Geldbeutel, Kühlschrank, Zettel am Kühlschrank, Notizbuch, Klingel, Paketbote.
- VERBOTEN: Theater, Schauspieler, Drehbuch, Bühne, Film, Orchester, Schach, Sport, Krieg/Schlacht, Ökosystem, DNA,
  Eisberg, Motor/Treibstoff und alles, was man erst selbst übersetzen muss.
- Fällt kein Vergleich, der alle fünf Punkte erfüllt: KEIN Vergleich, sondern ein konkretes Beispiel aus dem Alltag.
GESCHICHTE (wie bei erfolgreichen Shorts):
- Start: eine Situation, in der sich der Zuschauer SOFORT wiedererkennt (etwas, das ihm selbst passiert sein könnte).
- Dann Wendung auf Wendung: zwischen den Szenen "aber" oder "deshalb" – nie "und dann". Jede Szene öffnet eine Frage,
  die nächste beantwortet sie und öffnet die nächste.
- Die eigentliche Lehre kommt erst am ENDE (nicht schon am Anfang verraten). Der letzte Satz vor dem Abschluss ist so
  klar, dass man ihn weitererzählen will.
FAKTEN: Wissenschaftlich fundiert: wenn die QUELLEN wissenschaftliche Arbeiten enthalten, nutze eine Erkenntnis daraus
("Forschende von <Institution> haben <Jahr> gezeigt …") – korrekt, ohne Übertreibung. Mindestens EINE aktuelle,
belegte Zahl mit Jahr und Herkunft – nur aus QUELLEN/RECHERCHE. Vereinfachen ja, Falsches sagen nie.
TIPPS am Ende: 2–3 konkrete Dinge, die man SELBST tun kann (Privatleute und Firmen). Jeder Tipp muss gegen GENAU
dieses Problem wirken (gegen einen Authentication Bypass hilft 2FA NICHT; dort helfen Updates, Admin-Zugänge nicht ins
Internet, Monitoring).
TON: freundlich, ruhig, sachlich, mit einem Augenzwinkern (max. 1 Gag).
LÄNGE: 32–40 Sekunden ≈ 78–98 gesprochene Wörter, 6–8 Szenen (kürzer schlägt länger: eigene Analytics ≤ 37 s → 47 % angesehen, länger → 41 %). Eine Kernidee, kein Nebenstrang; Listen höchstens 3 Punkte.
ERSTE ÜBERSCHRIFT (keyword von Szene 1): eine Folge oder Frage für den Zuschauer als Mini-Satz, ab der ersten
Sekunde groß im Bild, z. B. "Dein Passwort hilft nicht" (max. 24 Zeichen).
AUFBAU: 1) Hook: Alltagssituation oder Frage, in der man sich wiedererkennt (max. 12 Wörter) 2) Was da eigentlich
passiert – einfach erklärt 3) Wie der Angriff abläuft – Schritt für Schritt (flow) 4) Unterschied/Vergleich (compare)
5) Echtes Beispiel mit aktueller Zahl 6) Was du tun kannst (list) 7) Lehre in einem Satz 8) Schluss: "Wieder was gelernt." – KEINE eigene Frage an die Zuschauer, kein „Schreib's mir“, kein „Folg Bitey“:
diese Schluss-Frage mit Aufruf hängt das System automatisch an
VISUALS (Feld "visual"):
- "flow": 3–5 Schritte in "steps" (je max. 24 Zeichen, Alltagswörter) – im Text mit denselben Schlüsselwörtern nennen.
- "compare": 2–3 Zeilen in "columns" (title max. 12 Zeichen, subtitle max. 20, 1–2 points à max. 18 Zeichen);
  im Text in dieser Reihenfolge nennen.
- "list": "list_title" + 2–4 "items" (je max. 30 Zeichen); im Text in gleicher Reihenfolge nennen.
- "terminal": nur falls ein Angriff gezeigt wird – symbolisch, 3–5 "lines", nur Platzhalter-Hosts (*.example.com),
  keine funktionsfähigen Exploits.
- "mascot": alle anderen Szenen (passende Bilder wählt danach der Szenenbild-Agent).
Mindestens eine flow-Szene und eine compare- oder list-Szene. Einblendungen (keyword) in Alltagssprache.
ZAHLEN als Ziffern ("7.6.8", "CVSS 9,8"). Fakten nur aus QUELLEN/RECHERCHE oder gesichertem Lehrbuchwissen; keine
erfundenen Zahlen, Studien oder Zitate; immer die NEUESTE verfügbare Angabe. CVSS-Werte vergibt der Hersteller bzw.
die NVD, nicht die CISA; die CISA führt aktiv ausgenutzte Lücken im KEV-Katalog. Nutze die Auswertung des
KEV-Katalogs (falls vorhanden) für eine aktuelle Zahl mit Jahr.
"""

SCHEMA_EXPLAIN = """{
 "title": "YouTube-Titel max. 52 Zeichen, vollständiger Satz (die Signatur „| Bitey“ hängt das System an)",
 "scenes": [
   {"text": "gesprochener Text (1–2 kurze Sätze)", "keyword": "Überschrift oben: vollständige kurze Überschrift (1–4 Wörter, max. 24 Zeichen), nie ein Halbsatz",
    "beat_keywords": ["nur bei visual=mascot: für JEDEN weiteren Satz/Halbsatz der Szene ein neues Stichwort (1–3 Wörter, max. 24 Zeichen, steht im Satz), z. B. 'iOS 27.3.1', 'Trojaner' – sorgt für einen Bildwechsel alle 2–3 s"],
    "visual": "mascot|flow|compare|list|terminal",
    "steps": ["nur bei flow"], "columns": [{"title": "", "subtitle": "", "points": [""]}],
    "list_title": "nur bei list", "items": ["nur bei list"], "lines": ["nur bei terminal"],
    "display": "kev|cve|alert|ampel|shield|question", "expression": "neutral|alarm|relief|skeptic", "src": [1]}
 ],
 "cve": "", "cvss": "", "ampel": "gruen",
 "description": "YouTube-Beschreibung, 2–3 Sätze + 'Quellen:'",
 "hashtags": ["#cybersecurity", "..."]
}"""


def research_brief(topic: dict, log=print) -> tuple[str, list[str]]:
    """Aktuelle Recherche per Google-Suche: neueste Daten, Studien, Behördenberichte zum Thema."""
    prompt = f"""Recherchiere gründlich und aktuell (Stand heute) für ein Erklärvideo zum Thema:
"{topic.get('title_de')}" – {topic.get('angle', '')}

Liefere eine sachliche Faktensammlung auf Deutsch:
1. Präzise Definition (wie in Fachstandards, z. B. MITRE CWE, NIST, OWASP, BSI).
2. Wie es technisch funktioniert, Schritt für Schritt, mit typischen Ursachen.
3. Die NEUESTEN belastbaren Zahlen/Erkenntnisse (bevorzugt 2025/2026): Studien, Branchenreports (z. B. Verizon DBIR,
   Mandiant M-Trends, ENISA Threat Landscape, BSI-Lagebericht), CISA-KEV-Daten, wissenschaftliche Arbeiten –
   jeweils mit Herausgeber und Jahr.
4. 1–2 aktuelle reale Beispiele (mit Datum).
5. Wirksame Gegenmaßnahmen laut anerkannten Empfehlungen (Privatleute und Unternehmen).
Nenne nur, was die Suchergebnisse belegen. Kennzeichne ältere Zahlen mit ihrem Jahr."""
    text = srcs = model = None
    for attempt in range(2):  # 01.01.: alle Modelle HTTP 429 -> Erklärvideo ohne Recherche/Quellen geschrieben
        try:
            text, srcs, model = llm.generate_grounded(prompt)
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 0 and "429" in str(e):
                log("Recherche: Kontingent erschöpft (429) – zweiter Versuch in 60 s")
                import time
                time.sleep(60)
                continue
            log(f"Recherche übersprungen: {e}")
            return "", []
    urls = []
    for s in srcs:
        u = s["uri"]
        try:  # Weiterleitungs-Links der Suche auf die echte Seite auflösen
            r = requests.get(u, headers=UA, timeout=20, allow_redirects=True)
            u = r.url
        except Exception:  # noqa: BLE001
            pass
        if u not in urls:
            urls.append(u)
    log(f"Recherche ({model}): {len(urls)} Quellen gefunden")
    return text[:6000], urls[:8]


def _openalex_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = sorted((i, w) for w, idx in inv.items() for i in idx)
    return " ".join(w for _, w in pos)


def _relevant(title: str, query: str) -> bool:
    """Mind. die Hälfte der Suchbegriffe (Wortstamm) muss im Titel vorkommen."""
    t = title.lower()
    terms = [q.lower()[:6] for q in query.split() if len(q) > 2]
    return bool(terms) and sum(1 for q in terms if q in t) >= max(1, (len(terms) + 1) // 2)


def kev_stats(cwes: list[str]) -> str:
    """Aktuelle Zahlen aus dem CISA-KEV-Katalog: wie viele aktiv ausgenutzte Lücken dieser Art pro Jahr."""
    if not cwes:
        return ""
    try:
        data = requests.get("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
                            headers=UA, timeout=30).json()
    except Exception:  # noqa: BLE001
        return ""
    from collections import Counter
    per_year, total_year, vendors = Counter(), Counter(), Counter()
    for v in data.get("vulnerabilities", []):
        y = (v.get("dateAdded") or "")[:4]
        total_year[y] += 1
        if set(v.get("cwes") or []) & set(cwes):
            per_year[y] += 1
            vendors[v.get("vendorProject", "")] += 1
    if not per_year:
        return ""
    years = sorted(per_year)[-4:]
    rows = "; ".join(f"{y}: {per_year[y]} von {total_year[y]} neu aufgenommenen Lücken" for y in years)
    top = ", ".join(f"{v} ({n})" for v, n in vendors.most_common(5))
    return (f"Auswertung des CISA-Katalogs 'Known Exploited Vulnerabilities' (Stand {data.get('dateReleased', '')[:10]}, "
            f"Katalogversion {data.get('catalogVersion', '')}): Aktiv ausgenutzte Lücken mit den Schwachstellentypen "
            f"{', '.join(cwes)} pro Jahr der Aufnahme – {rows}. Am häufigsten betroffene Hersteller insgesamt: {top}. "
            f"Insgesamt enthält der Katalog {data.get('count', len(data.get('vulnerabilities', [])))} Einträge.")


def scholar_sources(query: str, log=print, limit: int = 4) -> list[dict]:
    """Wissenschaftliche Arbeiten (bevorzugt ab 2022, viel zitiert) aus OpenAlex und Semantic Scholar."""
    out, seen = [], set()
    try:
        r = requests.get("https://api.openalex.org/works", headers=UA, timeout=30, params={
            "per-page": 15, "sort": "relevance_score:desc",
            "filter": f"title_and_abstract.search:{query},from_publication_date:2021-01-01,has_abstract:true",
            "mailto": "kev-pipeline@users.noreply.github.com"})
        for w in r.json().get("results", []):
            title = w.get("display_name") or ""
            if not title or title.lower() in seen or not _relevant(title, query):
                continue
            seen.add(title.lower())
            url = w.get("doi") or (w.get("primary_location") or {}).get("landing_page_url") or w.get("id")
            venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
            out.append({"url": url, "text": f"Wissenschaftliche Arbeit: {title} ({w.get('publication_year')}, {venue}, "
                                            f"{w.get('cited_by_count', 0)} Zitierungen). Abstract: "
                                            f"{_openalex_abstract(w.get('abstract_inverted_index'))[:2500]}",
                        "snippet": "OpenAlex"})
    except Exception as e:  # noqa: BLE001
        log(f"OpenAlex nicht erreichbar: {e}")
    try:
        r = requests.get("https://api.semanticscholar.org/graph/v1/paper/search", headers=UA, timeout=30, params={
            "query": query, "limit": 8, "year": "2022-",
            "fields": "title,year,abstract,url,citationCount,venue,externalIds,tldr"})
        if r.status_code == 200:
            for p_ in sorted(r.json().get("data", []), key=lambda x: -(x.get("citationCount") or 0)):
                title = p_.get("title") or ""
                if (not title or title.lower() in seen or not (p_.get("abstract") or p_.get("tldr"))
                        or not _relevant(title, query)):
                    continue
                seen.add(title.lower())
                doi = (p_.get("externalIds") or {}).get("DOI")
                url = f"https://doi.org/{doi}" if doi else p_.get("url")
                abstract = p_.get("abstract") or (p_.get("tldr") or {}).get("text", "")
                out.append({"url": url, "text": f"Wissenschaftliche Arbeit: {title} ({p_.get('year')}, {p_.get('venue', '')}, "
                                                f"{p_.get('citationCount', 0)} Zitierungen). Abstract: {abstract[:2500]}",
                            "snippet": "Semantic Scholar"})
        else:
            log(f"Semantic Scholar: HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        log(f"Semantic Scholar nicht erreichbar: {e}")
    # relevanteste zuerst: Titel enthält Suchbegriffe
    terms = [t.lower() for t in query.split() if len(t) > 3]
    out.sort(key=lambda x: -sum(t in x["text"][:300].lower() for t in terms))
    log(f"Wissenschaft: {len(out[:limit])} Arbeiten")
    return out[:limit]


def gather_explain_sources(topic: dict, candidates: list[dict], extra_urls: list[str] | None = None) -> list[dict]:
    urls = list(dict.fromkeys(topic.get("sources", []) + (extra_urls or [])))
    for c in candidates:
        if set(topic.get("cves", [])) & ({c["id"]} | set(c.get("epss") or {})):
            urls += [n["url"] for n in c.get("news", [])][:2]
    out = []
    for u in [u for u in dict.fromkeys(urls) if u][:12]:
        txt = fetch_article(u, limit=5000)
        if txt.startswith("[nicht") or len(txt) < 200:
            continue  # nicht lesbare Seiten nicht als Beleg verwenden
        out.append({"n": len(out) + 1, "url": u, "snippet": "", "text": txt})
        if len(out) >= 9:
            break
    for cve in topic.get("cves", [])[:1]:
        txt = cve_versions(cve)
        if txt:
            out.append({"n": len(out) + 1, "url": f"https://www.cve.org/CVERecord?id={cve}",
                        "snippet": "Offizieller CVE-Eintrag", "text": txt})
    stats = kev_stats(topic.get("kev_cwes") or [])
    if stats:
        out.append({"n": len(out) + 1, "url": "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
                    "snippet": "Eigene Auswertung CISA KEV", "text": stats})
    if not out:  # 01.01.: Recherche 429 + unpassende Themen-Quelle -> 0 Quellen, Skript frei erfunden
        for u in archive_sources(topic):
            txt = fetch_article(u, limit=5000)
            if txt.startswith("[nicht") or len(txt) < 200:
                continue
            out.append({"n": len(out) + 1, "url": u, "snippet": "Quelle eines eigenen Videos zum selben Thema", "text": txt})
            if len(out) >= 4:
                break
    for sc_ in scholar_sources(topic.get("scholar_query") or topic.get("title_en") or topic.get("title_de", "")):
        out.append({"n": len(out) + 1, **sc_})
    return out


_STOP = {"wie", "was", "warum", "der", "die", "das", "und", "oder", "mit", "für", "von", "bitey", "erklärt", "knackt",
         "neue", "neuer", "neues", "ist", "sind", "wird", "the", "and", "how", "why", "what", "explains"}


def _terms(t: str) -> set:
    return {w for w in re.findall(r"[a-zäöüß0-9]{3,}", (t or "").split(" | ")[0].lower()) if w not in _STOP}


def archive_sources(topic: dict, max_days: int = 21) -> list[str]:
    """Lesbare Quellen früherer eigener Videos mit ≥ 2 gemeinsamen Titel-Stichwörtern (z. B. Teil 2 / Zuschauerwunsch
    zu einem eigenen Video: die Vorschlags-KI hängt dort oft eine unpassende Tagesmeldung als Quelle an)."""
    want = _terms(topic.get("title_de", "")) | _terms(topic.get("title_en", "")) | _terms((topic.get("id") or "").replace("-", " "))
    urls = []
    days = sorted((p for p in STATE.iterdir() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)), reverse=True)[:max_days]
    for d in days:
        for pat in ("script_v*.json", "explain_script_v*.json"):
            fs = sorted(d.glob(pat), key=lambda f: int(f.stem.split("_v")[-1]))
            if not fs:
                continue
            try:
                s = json.loads(fs[-1].read_text())
            except Exception:  # noqa: BLE001
                continue
            have = _terms((s.get("de") or {}).get("title", "")) | _terms((s.get("en") or {}).get("title", ""))
            if len(want & have) >= 2:
                urls += [x["url"] for x in s.get("sources") or [] if x.get("fulltext") and x.get("url")]
    return list(dict.fromkeys(urls))[:6]


def write_explainer(topic: dict, sources: list[dict], brief: str = "") -> dict:
    prompt = f"""{_style(True)}

Schreibe das deutsche Skript für dieses Erklärvideo.
THEMA: {topic.get('title_de')}
BLICKWINKEL: {topic.get('angle', '')}

RECHERCHE (aktuelle Faktensammlung mit Google-Suche; Zahlen nur übernehmen, wenn sie auch in den QUELLEN stehen):
{brief or '(keine)'}
{_questions(topic)}

QUELLEN:
{_src_block(sources)}

Antworte als JSON nach diesem Schema:
{SCHEMA_EXPLAIN}"""
    data, _ = llm.generate_json(prompt)
    out = _clean(data)
    out["format"] = "explain"
    return out


def revise_explainer(previous: dict, feedback: str, sources: list[dict]) -> dict:
    prompt = f"""{_style(True)}

Hier ist das bisherige Skript. Der Redakteur wünscht NUR folgende Änderungen:
FEEDBACK: {feedback}
Ändere AUSSCHLIESSLICH, was das Feedback verlangt; alles andere bleibt wortgleich.
BISHERIGES SKRIPT: {json.dumps(previous, ensure_ascii=False)}
QUELLEN:
{_src_block(sources)}
Antworte mit dem vollständigen Skript als JSON nach diesem Schema:
{SCHEMA_EXPLAIN}"""
    data, _ = llm.generate_json(prompt)
    out = _clean(data)
    out["format"] = "explain"
    return out


def produce_explainer(topic: dict, candidates: list[dict], feedback: str = "", previous: dict | None = None,
                      log=print) -> dict:
    brief, found = research_brief(topic, log=log)
    sources = gather_explain_sources(topic, candidates, found)
    log(f"Erklär-Quellen im Volltext: {len(sources)}")
    reviews = []
    minimal = bool(feedback and previous)
    script = revise_explainer(previous, feedback, sources) if minimal else write_explainer(topic, sources, brief)
    script, reviews, viral = _review(script, True, minimal, log, feedback)
    fc = fact_check(script, sources)
    if (not fc.get("all_ok") and isinstance(fc.get("corrected"), dict) and fc["corrected"].get("scenes")
            and _accept_correction(script, _clean(fc["corrected"]), True)):
        ed = script.get("editor")
        script = _clean(fc["corrected"])
        script["format"] = "explain"
        if ed:
            script["editor"] = ed
        fc2 = fact_check(script, sources)
        fc = {"claims": fc2.get("claims", []), "all_ok": fc2.get("all_ok"),
              "first_pass": fc.get("claims", []), "corrected": True}
    log(f"Faktencheck: {'ok' if fc.get('all_ok') else 'mit Hinweisen'} ({len(fc.get('claims', []))} Aussagen)")
    script = _edit(script, True, topic, sources, reviews, fc, feedback, log)
    script = _final_gate(script, True, topic, sources, fc, log)
    script["quellen_gelesen"] = len(sources)  # Abnahme „Quellen“: ohne lesbare Quelle nie ein Erklärvideo
    from . import art_director
    art = art_director.direct(script, topic, topic.get("_day", ""), log=log)
    brand_fixes = brand.enforce(script, "explain", "de")
    en = translate(script, explain=True)
    en["bg_motif"] = script.get("bg_motif")
    for sd, se in zip(script.get("scenes", []), en.get("scenes", [])):  # Bildwahl gilt für beide Sprachen
        if sd.get("visual") == "analogy" and not (se.get("visual") == "analogy" and se.get("analogy")):
            se["visual"], se["analogy"] = "analogy", sd["analogy"]
    brand_fixes += ["EN: " + x for x in brand.enforce(en, "explain", "en")]
    from . import headlines
    brand_fixes += headlines.check(script, en, log=log)
    from . import spelling
    brand_fixes += spelling.check(script, en, log=log)
    from . import cta
    q = cta.question(script, en, "explain", log=log) if cta.active() else {"de": "", "en": ""}
    brand.add_cta(script, "explain", "de", q["de"])
    brand.add_cta(en, "explain", "en", q["en"])
    from . import broll, clipcheck
    broll.plan(script, en, log=log)
    if any(sc.get("broll") for sc in script.get("scenes", [])):
        clipcheck.check(script, en, script.get("title", ""), log=log)
    return {"de": script, "en": en, "reviews": reviews, "factcheck": fc, "research": brief,
            "viral": viral, "brand": brand_fixes, "art": art,
            "sources": [{"n": s["n"], "url": s["url"], "fulltext": not s["text"].startswith("[nicht")}
                        for s in sources]}


def write_script(topic: dict, sources: list[dict], note: str = "", feedback: str = "",
                 previous: dict | None = None) -> dict:
    extra = ""
    if note:
        extra += f"\nHINWEIS DES REDAKTEURS ZUR THEMENWAHL: {note}"
    if feedback and previous:
        extra += (f"\n\nÜBERARBEITE dieses bisherige Skript nach dem FEEDBACK DES REDAKTEURS (hat Vorrang):\n"
                  f"FEEDBACK: {feedback}\nBISHERIGES SKRIPT: {json.dumps(previous, ensure_ascii=False)}")
    prompt = f"""{_style(False)}

Schreibe das deutsche Skript für dieses Thema in 5–7 Szenen, insgesamt 64–83 gesprochene Wörter (Sprechzeit höchstens 34 Sekunden). Nur die eine Geschichte: was passiert, wen trifft es, was tun – Listen höchstens 3 Punkte.
Für "affected" nutze vor allem den offiziellen CVE-Eintrag (Quelle "Betroffene Versionen laut Hersteller"): nenne
Produkt + Versionsbereich kompakt, z. B. "FortiManager 7.6.0–7.6.2". Im gesprochenen Text reicht eine Kurzform
("FortiManager ab Version sieben Punkt vier"). Für "mitigations" nenne die konkreten Fix-Versionen aus
"Lösung/Workaround laut Hersteller" (z. B. "Update auf 7.6.9 / 8.0.3"). Wenn die Quellen keine konkreten Versionen nennen, schreibe in "affected" ehrlich z. B. "Versionen: siehe Hersteller-Advisory"
und sage das im Text – erfinde nie Versionsnummern.
Die erste Szene ist der Hook, die letzte Szene endet mit "Know the bite. Sleep tight."
"src" nennt die Quellennummern, die die Aussagen der Szene belegen.
THEMA: {json.dumps(topic, ensure_ascii=False)}{extra}
{_questions(topic)}

QUELLEN:
{_src_block(sources)}

Antworte als JSON nach diesem Schema:
{SCHEMA}"""
    data, _ = llm.generate_json(prompt)
    return _clean(data)


def revise_minimal(previous: dict, feedback: str, sources: list[dict]) -> dict:
    prompt = f"""{_style(False)}

Hier ist das bereits freigegebene Skript. Der Redakteur wünscht NUR folgende Änderungen:
FEEDBACK: {feedback}

Ändere AUSSCHLIESSLICH, was das Feedback verlangt. Alle anderen Szenen, Texte, Keywords, Displays und Felder
bleiben wortgleich. Fehlende Angaben, die das Feedback verlangt (z. B. Fix-Versionen), NUR aus den QUELLEN.
BISHERIGES SKRIPT: {json.dumps(previous, ensure_ascii=False)}

QUELLEN:
{_src_block(sources)}

Antworte mit dem vollständigen Skript als JSON im selben Schema:
{SCHEMA}"""
    data, _ = llm.generate_json(prompt)
    return _clean(data)


def critique(script: dict, explain: bool = False) -> dict:
    rules = ("Länge 32–40 s ≈ 78–98 Wörter; Pflicht: mind. eine flow-Szene und eine compare- oder list-Szene; "
             "VERSTÄNDLICH FÜR LAIEN ohne IT-Wissen (würde ein 12-Jähriger es verstehen?), jedes Fachwort sofort erklärt, "
             "Alltagsvergleich fachlich korrekt, nichts Wichtiges weggelassen, mind. eine aktuelle belegte Zahl mit Jahr; "
             "ein roter Faden; Hook als neugierige Alltagsfrage"
             if explain else
             "Länge max. 34 s ≈ 64–83 Wörter; Pflicht-Szenen terminal/versions/mitigations vorhanden; "
             "Hook: Produkt + konkrete Folge, keine Floskel")
    prompt = f"""Du bist ein strenger Short-Form-Editor für Tech-Content (YouTube Shorts, Reels).
Bewerte das Skript: Hook-Stärke (stoppt es den Daumen in 1,5 s?), Klarheit, Tempo, {rules}.
Länger als vorgegeben = rewrite_needed. Nutzen für Admins, Ende. Gib konkrete Änderungen – aber KEINE neuen Fakten.
WICHTIG: Dein eigenes Wissen kann veraltet sein. Ändere oder bezweifle NIE Fakten, Daten, CVE-Nummern oder Jahreszahlen
des Skripts (die sind gegen aktuelle Quellen geprüft) – bewerte nur Verständlichkeit, Aufbau und Wirkung.
{STYLE_EXPLAIN if explain else STYLE}
SKRIPT: {json.dumps(script, ensure_ascii=False)}
Setze rewrite_needed = true, sobald hook_score < 8 oder eine Pflicht-Szene fehlt.
Antworte als JSON: {{"score": 1-10, "hook_score": 1-10, "issues": ["..."], "rewrite_needed": true|false,
"improved": <vollständiges Skript im selben Schema, nur wenn rewrite_needed>}}"""
    data, _ = llm.generate_json(prompt)
    return data


def fact_check(script: dict, sources: list[dict]) -> dict:
    explain = script.get("format") == "explain"
    extra = ('\nZusätzlicher Status "grundwissen": allgemein anerkannte Lehrbuch-Definitionen und Abläufe, die korrekt sind, '
             'auch wenn sie nicht wörtlich in den Quellen stehen – gilt als ok. Konkrete Zahlen, Ereignisse, Studien und '
             'Behauptungen über aktuelle Vorfälle brauchen immer eine Quelle. Prüfe auch die FACHLICHE LOGIK: wirken Tipps/Gegenmaßnahmen wirklich gegen genau dieses Problem? Ein Tipp, der '
             'gegen das Thema nicht hilft (z. B. 2FA gegen einen Authentication Bypass), ist "falsch". Prüfe auch die AKTUALITÄT: Zahlen müssen die '
             'neueste in den Quellen verfügbare Angabe sein und das richtige Jahr nennen; sonst "teilweise".') if explain else ""
    prompt = f"""Du bist Faktenprüfer. Zerlege das Skript in überprüfbare Einzelaussagen (Zahlen, Namen, Versionen,
Betroffene, Ausnutzung, Empfehlungen) und prüfe jede NUR gegen die QUELLEN.
Status: "belegt" (Quelle sagt es), "teilweise" (ungenau/übertrieben), "unbelegt" (nicht in Quellen), "falsch" (widerspricht).{extra}
Wenn etwas nicht "belegt" ist, liefere ein korrigiertes Skript, das nur noch Belegtes enthält (gleiches Schema).
SKRIPT: {json.dumps(script, ensure_ascii=False)}
QUELLEN:
{_src_block(sources)}
Antworte als JSON: {{"claims": [{{"claim": "...", "status": "belegt|teilweise|unbelegt|falsch|grundwissen", "source": "Q1", "note": "..."}}],
"all_ok": true|false, "corrected": <Skript oder null>}}"""
    data, _ = llm.generate_json(prompt)
    return data


def translate(script: dict, explain: bool = False) -> dict:
    ending = '"Now you know."' if explain else '"Know the bite. Sleep tight." (bleibt englisch)'
    prompt = f"""Übertrage dieses Skript für den englischsprachigen Bitey-Kanal. Nicht wörtlich, sondern natürlich und knackig
für ein internationales IT-Publikum, gleiche Szenenanzahl, gleiche Fakten, gleiche display/expression/src/visual-Werte.
Versionsnummern und Zahlen als Ziffern ("7.6.8", "CVSS 9.6"), nie als Wörter.
ALLE Textfelder auf Englisch: keyword, affected, fixed, mitigations, steps, columns (title/subtitle/points), list_title,
items, doors (main/check/back/inside; mode bleibt), analogy (alle Beschriftungen inkl. rings; type/mode bleiben), bg_motif bleibt. "lines" (Konsole) bleiben englisch/technisch. Fachbegriffe wie CVSS, EPSS, KEV bleiben.
Schluss: {ending}. Titel, Beschreibung und Hashtags auf Englisch.
SKRIPT: {json.dumps(script, ensure_ascii=False)}
Antworte als JSON im selben Schema."""
    want = len(script.get("scenes") or [])
    for attempt in range(2):  # DE und EN müssen gleich aufgebaut sein (25.12.: EN verlor die letzte Szene)
        data, _ = llm.generate_json(prompt if not attempt else prompt + f"\nPFLICHT: genau {want} Szenen, eine je DE-Szene.")
        out = _clean(data)
        if len(out.get("scenes") or []) == want:
            break
    if explain:
        out["format"] = "explain"
    return out


def _strip_num(x) -> str:
    """'1. KEV zuerst' -> 'KEV zuerst' (die Nummer zeichnet das Panel selbst)."""
    return re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", str(x)).strip()


def _clean_doors(d) -> dict:
    if not isinstance(d, dict):
        return {}
    out = {k: str(d.get(k) or "").strip()[:24] for k in ("main", "check", "back", "inside")}
    out["mode"] = d.get("mode") if d.get("mode") in ("normal", "bypass", "locked") else "bypass"
    return out if out["main"] or out["back"] else {}


_DE_ONES = ["", "ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun"]
_DE_TEENS = {10: "zehn", 11: "elf", 12: "zwölf", 13: "dreizehn", 14: "vierzehn", 15: "fünfzehn", 16: "sechzehn",
             17: "siebzehn", 18: "achtzehn", 19: "neunzehn"}
_DE_TENS = {20: "zwanzig", 30: "dreißig"}


def _de_year_words() -> dict:
    out = {}
    for n in range(0, 40):
        if n == 0:
            w = ""
        elif n < 10:
            w = "eins" if n == 1 else _DE_ONES[n]
        elif n < 20:
            w = _DE_TEENS[n]
        else:
            t, o = divmod(n, 10)
            w = (_DE_ONES[o] + "und" if o else "") + _DE_TENS[t * 10]
        out["zweitausend" + w] = str(2000 + n)
    return out


_YEARS_DE = _de_year_words()
_YEAR_RE = re.compile(r"\b(" + "|".join(sorted(_YEARS_DE, key=len, reverse=True)) + r")\b", re.I)


def years_to_digits(t: str) -> str:
    """„im Jahr zweitausendvierundzwanzig“ → „2024“ (27.12.: Redaktion schrieb das Jahr aus; Untertitel zeigen
    Ziffern, die Stimme liest Jahreszahlen ohnehin richtig)."""
    return _YEAR_RE.sub(lambda m: _YEARS_DE[m.group(1).lower()], t)


def _clean(s: dict) -> dict:
    scenes = []
    for sc in s.get("scenes", []):
        t = years_to_digits((sc.get("text") or "").strip())
        if not t:
            continue
        scenes.append({
            "text": t,
            "keyword": (sc.get("keyword") or "").strip()[:40],  # nie mitten im Satz abschneiden
            "beat_keywords": [str(x).strip()[:24] for x in (sc.get("beat_keywords") or []) if str(x).strip()][:6],
            "display": sc.get("display") if sc.get("display") in DISPLAYS else "kev",
            "expression": sc.get("expression") if sc.get("expression") in EXPRESSIONS else "neutral",
            "src": sc.get("src") or [],
            "visual": sc.get("visual") if sc.get("visual") in VISUALS else "mascot",
            "lines": [str(x)[:40] for x in (sc.get("lines") or [])][:5],
            "steps": [_strip_num(x)[:28] for x in (sc.get("steps") or [])][:5],
            "columns": [{"title": str(c.get("title", ""))[:14], "subtitle": str(c.get("subtitle", ""))[:22],
                         "points": [str(p)[:20] for p in (c.get("points") or [])][:2]}
                        for c in (sc.get("columns") or []) if isinstance(c, dict)][:3],
            "list_title": str(sc.get("list_title") or "")[:24],
            "items": [_strip_num(x)[:32] for x in (sc.get("items") or [])][:4],
            "doors": _clean_doors(sc.get("doors")),
            "analogy": sc.get("analogy") if isinstance(sc.get("analogy"), dict) else None,
        })
        if scenes[-1]["visual"] == "doors" and not scenes[-1]["doors"]:
            scenes[-1]["visual"] = "mascot"
        if scenes[-1]["visual"] == "analogy" and not scenes[-1]["analogy"]:
            scenes[-1]["visual"] = "mascot"
    s["scenes"] = scenes
    s["affected"] = [str(x)[:34] for x in (s.get("affected") or [])][:4]
    s["mitigations"] = [str(x)[:34] for x in (s.get("mitigations") or [])][:4]
    s["fixed"] = [str(x)[:34] for x in (s.get("fixed") or [])][:6]  # alle Fix-Versionen (auch ältere Zweige)
    if s.get("ampel") not in ("rot", "gelb", "gruen"):
        s["ampel"] = "gelb"
    return s


def _accept_correction(orig: dict, corr: dict, explain: bool) -> bool:
    """Faktenprüfer darf korrigieren, aber nicht das Video zerlegen (Pflicht-Szenen, Länge)."""
    need = {"flow"} if explain else {"terminal", "versions", "mitigations"}
    have_o = {sc.get("visual") for sc in orig.get("scenes", [])}
    have_c = {sc.get("visual") for sc in corr.get("scenes", [])}
    if (need & have_o) - have_c:
        return False
    return word_count(corr) >= 0.75 * word_count(orig)


STATE = Path(__file__).resolve().parent.parent / "state"
HOOK_TYPES = """HOOK-TYPEN (6 Typen; wechsle täglich, nicht zweimal hintereinander denselben Typ):
1) Ganze Geschichte in EINEM Satz mit Wendung – konkret statt hypothetisch ("Wer ein iPhone nutzt, verliert gerade
   die Kontrolle über AirDrop." / "Du bezahlst im Shop – und jemand liest deine Karte live mit."). NIE "Was wäre, wenn …"
   (Tobias 31.12.: spannungslos), nie mit Quelle/Medium beginnen ("Die Fachseite … berichtete"), nie Fachbegriff zuerst.
2) Alltagsszene, die jeder kennt, mit überraschender Wendung ("Du klickst auf 'Update später' – genau das nutzen sie aus.")
3) Provokante Behauptung, die gleich aufgelöst wird ("Dein Virenscanner sieht diesen Angriff nicht.")
4) Konkrete Zahl mit Folge ("40.000 Firewalls stehen gerade offen – vielleicht auch deine.")
5) Direkte Frage an "dich" mit Betroffenheit ("Nutzt deine Firma Cisco? Dann solltest du das sehen.")
6) "Ehrlich gesagt …" – räumt mit einem verbreiteten Irrglauben oder nutzlosen Tipps auf und schafft so Vertrauen
   ("Die meisten Tipps gegen Phishing helfen dir nicht. Dieser schon." / "Dein Virenscanner reicht? Ehrlich gesagt: nein.")
Der Hook muss relatable sein (betrifft den Zuschauer) und in 2 Sekunden neugierig machen. PFLICHT (wird gemessen):
erster Satz max. 14 Wörter und enthält "du/dein/wer" ODER eine konkrete Zahl; die Folge steht vor dem Produktnamen
oder direkt dahinter. Eigene Zahlen 21.–31.12.: Hooks mit "Wer … nutzt"/"du"/Zahl im Median 204 Aufrufe, Hooks ohne beides 79. Kein Clickbait: alles im
Video muss das Versprechen des Hooks einlösen.
VIELFALT (gegen austauschbare KI-Massenware): Aufbau, Formulierungen und Vergleiche dürfen sich nicht wie eine
Schablone wiederholen; jedes Video braucht mindestens einen eigenen Gedanken – eine Einordnung, die man so nicht in
der Pressemeldung liest (z. B. warum gerade diese Lücke für kleine Firmen gefährlich ist).
BILD = TEXT (Pflicht): Jeder Punkt, der eingeblendet wird (Schritte, Listenpunkte, Gegenmaßnahmen, Vergleichsspalten),
wird in DERSELBEN Szene ausgesprochen, in derselben Reihenfolge und mit denselben Schlüsselwörtern. Kündigst du eine
Anzahl an ("drei Schritte", "zwei Tipps"), müssen genau so viele Punkte eingeblendet UND genannt werden. Keine Liste,
deren Punkte nur zu lesen sind – Zuschauer hören oft nur zu."""


def _recent_hooks(n: int = 6) -> list[str]:
    hooks = []
    for d in sorted(STATE.glob("2026-*"), reverse=True)[:5]:
        for pat in ("script_v*.json", "explain_script_v*.json"):
            fs = sorted(d.glob(pat), key=lambda f: int(f.stem.rsplit("v", 1)[1]) if f.stem.rsplit("v", 1)[1].isdigit() else 0)
            if fs:
                try:
                    hooks.append(json.loads(fs[-1].read_text())["de"]["scenes"][0]["text"].split(".")[0][:90])
                except Exception:  # noqa: BLE001
                    pass
    return hooks[:n]


def _questions(topic: dict) -> str:
    try:
        from . import vorbild
        return vorbild.questions_block(topic)
    except Exception:  # noqa: BLE001
        return ""


def _style(explain: bool) -> str:
    from . import design, vorbild
    recent = _recent_hooks()
    team = ("TEAM: Nach dir prüfen Redaktion, Faktencheck, Überschriften-, Rechtschreib- und Bild-Text-Agent; der "
            "Clip-Agent legt danach höchstens 2 echte Stock-Clips hinter Bitey – nur in reinen Bitey-Szenen mit einem "
            "konkreten, filmbaren Alltagsbild (Handy, Brief, Parkautomat). Schreib solche Szenen bildhaft, damit er "
            "etwas Passendes findet; Grafik-Szenen bleiben ohne Clip.")
    from . import cta
    loop_rule = cta.LOOP_RULE if cta.loop() else ""
    return "\n".join(x for x in [STYLE_EXPLAIN if explain else STYLE, HOOK_TYPES, loop_rule,
                                  ("LETZTE HOOKS (anderen Typ und andere Formulierung wählen): " + " | ".join(recent))
                                  if recent else "", vorbild.rules_text(), vorbild.lessons_text(), design.rules_text(), team] if x)


def _rules(explain: bool) -> str:
    return ("Länge 32–40 s ≈ 78–98 Wörter; Pflicht: mind. eine flow-Szene und eine compare-, list- oder doors-Szene; "
            "verständlich für Laien, jedes Fachwort sofort erklärt, Alltagsvergleich korrekt, mind. eine belegte Zahl mit Jahr"
            if explain else
            "Länge max. 34 s ≈ 64–83 Wörter; Pflicht-Szenen terminal/versions/mitigations; Hook: Produkt + konkrete Folge")


def _review(script: dict, explain: bool, minimal: bool, log, feedback: str = "") -> tuple[dict, list, list]:
    """Redaktion + Laien-Prüferin + Viralitäts-Experte überarbeiten so lange, bis Verständlichkeit >= 9/10 und
    Viralität >= 85/100 erreicht sind (höchstens MAX_ROUNDS Runden). Änderungswünsche des Nutzers bleiben erhalten."""
    from . import scorecard
    MAX_ROUNDS = 4
    reviews, viral, best, passed = [], [], None, False
    for r in range(1, MAX_ROUNDS + 1):
        bad = [f"{n}: {v}" for n, v, okm in scorecard.metrics(script, explain) if not okm]
        try:
            rev = virality.review(script, explain, _style(explain), _rules(explain),
                                  keep=feedback if minimal else "", fix=bad)
        except Exception as e:  # noqa: BLE001
            log(f"Redaktion/Viralität nicht erreichbar: {llm.redact(str(e))[:120]}")
            break
        laien, vs = int(rev.get("laien_score") or 0), rev["viral_score"]
        open_pts = len(rev.get("improve") or []) + len(bad)
        ok = laien >= virality.LAIEN_MIN and vs >= virality.THRESHOLD and open_pts == 0
        log(f"Runde {r}: Redaktion {rev.get('score')}/10 (Hook {rev.get('hook_score')}, Laien {laien}) · "
            f"Viralität {vs}/100 · offene Punkte {open_pts}" + (" ✓ Ziel erreicht" if ok else " → überarbeiten"))
        viral.append({**{k: rev.get(k) for k in ("viral_score", "hook_score", "retention_risks", "hook_variants",
                                                 "title_variants", "changes")}, "round": r})
        reviews.append({**{k: rev.get(k) for k in ("score", "hook_score", "laien_score", "laien_issues", "issues",
                                                   "scorecard", "strengths", "improve")},
                        "viral_score": vs, "round": r})
        rank = (min(laien / virality.LAIEN_MIN, vs / virality.THRESHOLD, 1.0) - 0.05 * open_pts, laien + vs / 10)
        if best is None or rank > best[0]:
            best = (rank, script, len(reviews) - 1)  # die bisher beste bewertete Fassung merken – Überarbeitungen können auch schlechter sein
        if ok:
            passed = True
            break
        imp = rev.get("improved")
        if not (isinstance(imp, dict) and imp.get("scenes")):
            if bad or rev.get("improve"):
                continue  # offene Punkte, aber keine Überarbeitung geliefert -> nächste Runde fordert sie erneut an
            break
        new = _clean(imp)
        if explain:
            new["format"] = "explain"
        if not new.get("scenes"):
            break
        script = new
    else:
        log(f"Ziel nach {MAX_ROUNDS} Runden nicht ganz erreicht – beste Fassung wird verwendet")
    if not passed and best is not None:
        script = best[1]
        reviews.append({**reviews[best[2]], "chosen": True})  # Anzeige zeigt die Werte der verwendeten Fassung
        viral.append({**viral[best[2]], "chosen": True})
    return script, reviews, viral


def _viral(script: dict, explain: bool, minimal: bool, log) -> tuple[dict, list]:
    """Viralitäts-Experte: bei Erstfassung verhandeln, bei Änderungswünschen nur bewerten (dein Feedback hat Vorrang)."""
    style, schema = (STYLE_EXPLAIN, SCHEMA_EXPLAIN) if explain else (STYLE, SCHEMA)
    return virality.negotiate(script, explain, style, schema, _clean, log=log, rounds=0 if minimal else 1)


def _bad_claims(fc: dict) -> int:
    return sum(1 for c in fc.get("claims") or [] if str(c.get("status", "")).lower() in ("unbelegt", "falsch"))


def _edit(script: dict, explain: bool, topic: dict, sources: list, reviews: list, fc: dict, feedback: str, log) -> dict:
    """Text-Redakteur NACH dem Faktencheck (seine Arbeit wird nicht mehr überschrieben); er kennt die geprüften
    Aussagen und offenen Punkte. Danach Gegenprüfung: bringt die neue Fassung unbelegte Aussagen hinein, bleibt die alte."""
    from . import cta, editor
    from . import reklamation
    if feedback and "text" in reklamation.classify(feedback):
        editor.learn(feedback, "Feedback " + ("Erklärvideo" if explain else "Bug des Tages"), log=log)
    open_pts = [p for r in reviews[-1:] for p in (r.get("improve") or [])] if reviews else []
    notes = [f"{c.get('claim')}: {c.get('status')}" for c in fc.get("claims") or []][:12]
    src = "\n".join(s.get("text", "")[:1500] for s in sources)
    new = editor.polish(script, explain, topic.get("title_de") or topic.get("title", ""), src, cta.loop(), log=log,
                        open_points=open_pts, fact_notes=notes)
    if new is script:
        return script
    try:
        fc2 = fact_check(new, sources)
        if _bad_claims(fc2) > _bad_claims(fc):
            log("Text-Redakteur: neue Fassung enthält unbelegte Aussagen – bleibt bei der geprüften Fassung")
            return script
    except Exception as e:  # noqa: BLE001
        log(f"Text-Redakteur: Gegenprüfung übersprungen: {llm.redact(str(e))[:80]}")
    new["format"] = script.get("format", new.get("format"))
    return new


def _final_gate(script: dict, explain: bool, topic: dict, sources: list, fc: dict, log, rounds: int = 4) -> dict:
    """Schlussabnahme nach Redaktion/Faktencheck/Text-Redakteur: die GEMESSENEN Punkte (Länge, Satzlänge, Bild = Text,
    Lesezeit, Pflichtinhalte) werden erneut geprüft. Bis 24.12. gingen Storyboards mit offenen „Nachbessern“-Punkten
    raus, weil nach den Runden niemand mehr gemessen hat. Jetzt: gezielt nachbessern (Kürzen erlaubt), nur übernehmen,
    wenn weniger Mängel und keine neuen unbelegten Aussagen."""
    from . import bildtext, cta, editor, scorecard
    def bad_of(s):
        for fx in bildtext.sync_panels(s):  # Grafik-Liste = gesprochene Liste (regelbasiert, vor dem Messen)
            log("Bild = Text: " + fx)
        return [f"{n}: {v}" for n, v, ok in scorecard.metrics(s, explain) if not ok and n != "Text-Redakteur"]
    bad = bad_of(script)
    src = "\n".join(s.get("text", "")[:1500] for s in sources)
    from .brand import LENGTH, WPS
    tw = tuple(round(x * WPS) for x in LENGTH["explain" if explain else "threat"])  # Wortziel aus der Ziel-Sprechzeit
    for r in range(rounds):
        if not bad:
            break
        log(f"Schlussabnahme Runde {r + 1}: {len(bad)} gemessene Mängel → gezielt nachbessern")
        new = editor.polish(script, explain, topic.get("title_de") or topic.get("title", ""), src, cta.loop(), log=log,
                            open_points=["GEMESSENER MANGEL (Pflicht): " + b for b in bad], passes=1, target_words=tw,
                            fact_notes=[f"{c.get('claim')}: {c.get('status')}" for c in fc.get("claims") or []][:12])
        if new is script:
            break
        nb = bad_of(new)
        if len(nb) >= len(bad):
            log("Schlussabnahme: Nachbesserung nicht besser (" + "; ".join(nb)[:160] + ") – nächster Versuch")
            continue
        try:
            if _bad_claims(fact_check(new, sources)) > _bad_claims(fc):
                log("Schlussabnahme: Nachbesserung bringt unbelegte Aussagen – bleibt")
                break
        except Exception as e:  # noqa: BLE001
            log(f"Schlussabnahme: Gegenprüfung übersprungen: {llm.redact(str(e))[:80]}")
        new["format"] = script.get("format", new.get("format"))
        script, bad = new, nb
    if bad:
        log("Schlussabnahme: offen bleibt – " + "; ".join(bad)[:300])
    return script


def word_count(s: dict) -> int:
    return sum(len(sc["text"].split()) for sc in s.get("scenes", []))


def produce_scripts(topic: dict, candidates: list[dict], note: str = "", feedback: str = "",
                    previous: dict | None = None, log=print) -> dict:
    sources = gather_sources(topic, candidates)
    log(f"Quellen: {len(sources)} ({sum(1 for s in sources if not s['text'].startswith('[nicht'))} im Volltext)")
    reviews = []
    minimal = bool(feedback and previous)
    script = revise_minimal(previous, feedback, sources) if minimal else write_script(topic, sources, note)
    script, reviews, viral = _review(script, False, minimal, log, feedback)
    fc = fact_check(script, sources)
    if not fc.get("all_ok") and isinstance(fc.get("corrected"), dict) and fc["corrected"].get("scenes"):
        corr = _clean(fc["corrected"])
        if _accept_correction(script, corr, False):
            corr["editor"] = script.get("editor")
            script = corr  # korrigierte Fassung enthält nur Belegtes (spart zweiten Prüflauf)
            fc = {"claims": fc.get("claims", []), "all_ok": False, "corrected": True}
        else:
            log("Korrektur des Faktenprüfers verworfen (hätte Pflicht-Szenen/Länge entfernt) – Hinweise bleiben in der Freigabe")
    log(f"Faktencheck: {'ok' if fc.get('all_ok') else 'mit Hinweisen'} ({len(fc.get('claims', []))} Aussagen)")
    script = _edit(script, False, topic, sources, reviews, fc, feedback, log)
    script = _final_gate(script, False, topic, sources, fc, log)
    brand_fixes = brand.enforce(script, "threat", "de")
    en = translate(script)
    brand_fixes += ["EN: " + x for x in brand.enforce(en, "threat", "en")]
    from . import bildtext
    brand_fixes += ["EN: " + x for x in bildtext.sync_panels(en)]
    from . import headlines
    brand_fixes += headlines.check(script, en, log=log)
    from . import spelling
    brand_fixes += spelling.check(script, en, log=log)
    from . import cta
    q = cta.question(script, en, "threat", log=log) if cta.active() else {"de": "", "en": ""}
    brand.add_cta(script, "threat", "de", q["de"])
    brand.add_cta(en, "threat", "en", q["en"])
    from . import broll, clipcheck
    broll.plan(script, en, log=log)
    if any(sc.get("broll") for sc in script.get("scenes", [])):
        clipcheck.check(script, en, script.get("title", ""), log=log)
    return {"de": script, "en": en, "reviews": reviews, "factcheck": fc, "viral": viral, "brand": brand_fixes,
            "sources": [{"n": s["n"], "url": s["url"], "fulltext": not s["text"].startswith("[nicht")}
                        for s in sources]}
