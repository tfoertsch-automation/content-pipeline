"""Skript-Agent, Hook-Kritiker und Faktencheck.

Ablauf: Quelltexte holen -> Skript DE -> Kritik/Überarbeitung (max. 2 Runden)
-> Faktencheck gegen Quelltexte -> ggf. Korrektur -> englische Fassung.
"""
from __future__ import annotations

import html as _html
import json
import re

import requests

from . import llm

UA = {"User-Agent": "Mozilla/5.0 (kev-content-pipeline)"}
DISPLAYS = ["kev", "cve", "alert", "ampel", "shield", "question"]
VISUALS = ("mascot", "terminal", "versions", "mitigations", "flow", "compare", "list")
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
        if set(topic.get("cves", [])) & set([c["id"]] + [x for x in (c.get("epss") or {})]):
            urls += [n["url"] for n in c.get("news", [])]
            if c.get("kev"):
                urls.append(c["kev"]["url"])
    urls = [u for u in dict.fromkeys(urls) if u][:5]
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
STYLE = """KANAL: "KEV" – ein Roboter-Käfer erklärt jeden Morgen den wichtigsten Security-Bug des Tages.
ZIELGRUPPE: IT-Admins, Security-Leute, technisch interessierte Entscheider.
TON: knapp, präzise, sachlich mit trockenem Unterton (max. 1 kleiner Gag), nie reißerisch, keine Panikmache,
keine Umgangssprache wie "brennt die Hütte".
FORMAT: Hochkant-Short, 40–55 Sekunden. Gesprochen von KEV in der Ich-Form ("Ich hab da was gefunden …").
AUFBAU: 1) Hook 2) Was ist passiert 3) So läuft der Angriff (Terminal-Szene) 4) Betroffene Versionen
5) Wie schlimm (KEV/CVSS/aktive Ausnutzung) 6) Gegenmaßnahmen 7) Abschluss: "Patch it. – KEV".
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
- genau eine Szene mit "visual": "mitigations": nennt im Text die wichtigsten Gegenmaßnahmen (Patch-Version, Workaround).
- alle anderen Szenen: "visual": "mascot".
DISPLAY-REGELN: "shield" NUR bei Lösung/Entwarnung/Schluss; "alert" bei Angriff/Gefahr; "cve" wenn die CVE gezeigt wird;
"kev" wenn es um aktive Ausnutzung/KEV geht; "ampel" beim Handlungsaufruf; "question" bei Zweifel/Hype.
Expression passend: "alarm" bei Gefahr, "skeptic" bei Zweifel, "relief" nur am Schluss/bei Lösung, sonst "neutral".
CVE-NUMMERN NIE komplett vorlesen (klingt schlecht) – sag "die Lücke" oder nenne nur das Produkt; die Nummer steht auf dem Display.
"Ich hab da was gefunden" höchstens als allerersten Satz, nie mitten im Skript.
REGELN: Nur Fakten aus den QUELLEN. Keine erfundenen Zahlen, Versionen, Opfer, Zitate.
ZAHLEN: Versionsnummern IMMER als Ziffern mit Punkten schreiben ("7.6.8", "8.0.1 bis 8.0.2"), NIE als Wörter.
CVSS auf Deutsch als "CVSS 9,6", auf Englisch "CVSS 9.6". Auch sonst Zahlen als Ziffern."""

SCHEMA = """{
 "title": "YouTube-Titel max. 70 Zeichen",
 "scenes": [
   {"text": "gesprochener Text dieser Szene (1–2 kurze Sätze)",
    "keyword": "Einblendung oben, max. 22 Zeichen",
    "visual": "mascot|terminal|versions|mitigations",
    "lines": ["nur bei terminal: 3–5 symbolische Konsolenzeilen"],
    "display": "kev|cve|alert|ampel|shield|question",
    "expression": "neutral|alarm|relief|skeptic",
    "src": [1]}
 ],
 "cve": "CVE-… oder leer", "cvss": "z. B. 9.8 oder leer", "ampel": "rot|gelb|gruen",
 "affected": ["betroffene Produkte/Versionen laut Quellen, max. 4 Einträge à 30 Zeichen, z. B. 'FortiManager 7.6.0–7.6.2'"],
 "fixed": ["Zielversionen fürs Update laut Hersteller, max. 3 Einträge à 30 Zeichen, z. B. 'FortiManager 7.6.9+'"],
 "mitigations": ["Gegenmaßnahmen, max. 4 Einträge à 30 Zeichen, z. B. 'Update auf 7.6.9 / 8.0.3', 'Admin-GUI nicht ins Internet'"],
 "description": "YouTube-Beschreibung, 2–3 Sätze + Hinweis 'Quellen:'",
 "hashtags": ["#cybersecurity", "..."]
}"""


STYLE_EXPLAIN = """FORMAT: "KEV erklärt" – KEV, ein Roboter-Käfer, erklärt ein Security-Konzept verständlich und korrekt.
ZIELGRUPPE: IT-Admins, Security-Einsteiger, technisch interessierte Entscheider.
TON: ruhig, sachlich, klar, mit einem Beispiel aus der Praxis; trockener Humor erlaubt (max. 1 Gag).
Ich-Form von KEV ist erlaubt, aber sparsam. Keine Umgangssprache, keine Panikmache.
LÄNGE: 75–95 Sekunden ≈ 170–215 gesprochene Wörter, 8–11 Szenen.
AUFBAU: 1) Hook: Frage oder überraschende These (max. 12 Wörter) 2) Warum das wichtig ist
3) Das Konzept Schritt für Schritt (flow) 4) Gegenüberstellung/Unterscheidung (compare) oder Merkliste (list)
5) Praxisbeispiel 6) Was du daraus mitnimmst (list) 7) Schluss: "Wieder was gelernt. – KEV".
VISUALS (Feld "visual"):
- "flow": 3–5 Schritte in "steps" (je max. 24 Zeichen) – wird Schritt für Schritt eingeblendet, während du sie nennst.
  Nenne jeden Schritt im Text mit genau dem Schlüsselwort, das im Schritt steht.
- "compare": 2–3 Spalten in "columns" (title max. 12 Zeichen, subtitle max. 20, 1–2 points à max. 18 Zeichen);
  nenne die Spaltentitel im Text in dieser Reihenfolge.
- "list": "list_title" + 2–4 "items" (je max. 30 Zeichen); im Text in gleicher Reihenfolge nennen.
- "terminal": nur falls ein Angriff gezeigt wird – symbolisch, 3–5 "lines", nur Platzhalter-Hosts (*.example.com),
  keine funktionsfähigen Exploits.
- "mascot": alle anderen Szenen.
Mindestens eine flow-Szene und eine compare- oder list-Szene. Nie zwei Panel-Szenen direkt hintereinander mit gleichem Typ.
ZAHLEN als Ziffern ("7.6.8", "CVSS 9,8"). Nur Fakten aus den QUELLEN; allgemein anerkanntes Grundlagenwissen ist ok,
aber keine erfundenen Zahlen, Studien oder Zitate."""

SCHEMA_EXPLAIN = """{
 "title": "YouTube-Titel max. 70 Zeichen",
 "scenes": [
   {"text": "gesprochener Text (1–2 kurze Sätze)", "keyword": "Einblendung oben, max. 22 Zeichen",
    "visual": "mascot|flow|compare|list|terminal",
    "steps": ["nur bei flow"], "columns": [{"title": "", "subtitle": "", "points": [""]}],
    "list_title": "nur bei list", "items": ["nur bei list"], "lines": ["nur bei terminal"],
    "display": "kev|cve|alert|ampel|shield|question", "expression": "neutral|alarm|relief|skeptic", "src": [1]}
 ],
 "cve": "", "cvss": "", "ampel": "gruen",
 "description": "YouTube-Beschreibung, 2–3 Sätze + 'Quellen:'",
 "hashtags": ["#cybersecurity", "..."]
}"""


def gather_explain_sources(topic: dict, candidates: list[dict]) -> list[dict]:
    urls = list(dict.fromkeys(topic.get("sources", [])))
    for c in candidates:
        if set(topic.get("cves", [])) & ({c["id"]} | set(c.get("epss") or {})):
            urls += [n["url"] for n in c.get("news", [])][:2]
    out = []
    for i, u in enumerate([u for u in dict.fromkeys(urls) if u][:6], 1):
        out.append({"n": i, "url": u, "snippet": "", "text": fetch_article(u, limit=6000)})
    for cve in topic.get("cves", [])[:1]:
        txt = cve_versions(cve)
        if txt:
            out.append({"n": len(out) + 1, "url": f"https://www.cve.org/CVERecord?id={cve}",
                        "snippet": "Offizieller CVE-Eintrag", "text": txt})
    return out


def write_explainer(topic: dict, sources: list[dict]) -> dict:
    prompt = f"""{STYLE_EXPLAIN}

Schreibe das deutsche Skript für dieses Erklärvideo.
THEMA: {topic.get('title_de')}
BLICKWINKEL: {topic.get('angle', '')}

QUELLEN:
{_src_block(sources)}

Antworte als JSON nach diesem Schema:
{SCHEMA_EXPLAIN}"""
    data, _ = llm.generate_json(prompt)
    out = _clean(data)
    out["format"] = "explain"
    return out


def revise_explainer(previous: dict, feedback: str, sources: list[dict]) -> dict:
    prompt = f"""{STYLE_EXPLAIN}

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
    sources = gather_explain_sources(topic, candidates)
    ok = sum(1 for s in sources if not s["text"].startswith("[nicht"))
    log(f"Erklär-Quellen: {len(sources)} ({ok} im Volltext)")
    reviews = []
    minimal = bool(feedback and previous)
    script = revise_explainer(previous, feedback, sources) if minimal else write_explainer(topic, sources)
    for _ in range(0 if minimal else 2):
        rev = critique(script, explain=True)
        reviews.append({k: rev.get(k) for k in ("score", "hook_score", "issues")})
        log(f"Kritik: {rev.get('score')}/10, Hook {rev.get('hook_score')}/10")
        if rev.get("rewrite_needed") and isinstance(rev.get("improved"), dict) and rev["improved"].get("scenes"):
            script = _clean(rev["improved"])
            script["format"] = "explain"
        else:
            break
    if minimal:
        rev = critique(script, explain=True)
        reviews.append({k: rev.get(k) for k in ("score", "hook_score", "issues")})
    fc = fact_check(script, sources)
    if not fc.get("all_ok") and isinstance(fc.get("corrected"), dict) and fc["corrected"].get("scenes"):
        script = _clean(fc["corrected"])
        script["format"] = "explain"
        fc2 = fact_check(script, sources)
        fc = {"claims": fc2.get("claims", []), "all_ok": fc2.get("all_ok"),
              "first_pass": fc.get("claims", []), "corrected": True}
    log(f"Faktencheck: {'ok' if fc.get('all_ok') else 'mit Hinweisen'} ({len(fc.get('claims', []))} Aussagen)")
    en = translate(script, explain=True)
    return {"de": script, "en": en, "reviews": reviews, "factcheck": fc,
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
    prompt = f"""{STYLE}

Schreibe das deutsche Skript für dieses Thema in 6–8 Szenen, insgesamt 95–112 gesprochene Wörter (das Video darf höchstens 58 Sekunden dauern).
Für "affected" nutze vor allem den offiziellen CVE-Eintrag (Quelle "Betroffene Versionen laut Hersteller"): nenne
Produkt + Versionsbereich kompakt, z. B. "FortiManager 7.6.0–7.6.2". Im gesprochenen Text reicht eine Kurzform
("FortiManager ab Version sieben Punkt vier"). Für "mitigations" nenne die konkreten Fix-Versionen aus
"Lösung/Workaround laut Hersteller" (z. B. "Update auf 7.6.9 / 8.0.3"). Wenn die Quellen keine konkreten Versionen nennen, schreibe in "affected" ehrlich z. B. "Versionen: siehe Hersteller-Advisory"
und sage das im Text – erfinde nie Versionsnummern.
Die erste Szene ist der Hook, die letzte Szene endet mit "Patch it. – KEV".
"src" nennt die Quellennummern, die die Aussagen der Szene belegen.
THEMA: {json.dumps(topic, ensure_ascii=False)}{extra}

QUELLEN:
{_src_block(sources)}

Antworte als JSON nach diesem Schema:
{SCHEMA}"""
    data, _ = llm.generate_json(prompt)
    return _clean(data)


def revise_minimal(previous: dict, feedback: str, sources: list[dict]) -> dict:
    prompt = f"""{STYLE}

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
    rules = ("Länge 75–95 s ≈ 170–215 Wörter; Pflicht: mind. eine flow-Szene und eine compare- oder list-Szene; "
             "verständlich für Admins ohne Spezialwissen; ein roter Faden; Hook als Frage oder überraschende These"
             if explain else
             "Länge max. 58 s ≈ 95–112 Wörter; Pflicht-Szenen terminal/versions/mitigations vorhanden; "
             "Hook: Produkt + konkrete Folge, keine Floskel")
    prompt = f"""Du bist ein strenger Short-Form-Editor für Tech-Content (YouTube Shorts, Reels).
Bewerte das Skript: Hook-Stärke (stoppt es den Daumen in 1,5 s?), Klarheit, Tempo, {rules}.
Länger als vorgegeben = rewrite_needed. Nutzen für Admins, Ende. Gib konkrete Änderungen – aber KEINE neuen Fakten.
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
             'Behauptungen über aktuelle Vorfälle brauchen immer eine Quelle.') if explain else ""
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
    ending = '"Now you know. – KEV"' if explain else '"Patch it. – KEV"'
    prompt = f"""Übertrage dieses Skript für den englischsprachigen KEV-Kanal. Nicht wörtlich, sondern natürlich und knackig
für ein internationales IT-Publikum, gleiche Szenenanzahl, gleiche Fakten, gleiche display/expression/src/visual-Werte.
Versionsnummern und Zahlen als Ziffern ("7.6.8", "CVSS 9.6"), nie als Wörter.
ALLE Textfelder auf Englisch: keyword, affected, fixed, mitigations, steps, columns (title/subtitle/points), list_title,
items. "lines" (Konsole) bleiben englisch/technisch. Fachbegriffe wie CVSS, EPSS, KEV bleiben.
Schluss: {ending}. Titel, Beschreibung und Hashtags auf Englisch.
SKRIPT: {json.dumps(script, ensure_ascii=False)}
Antworte als JSON im selben Schema."""
    data, _ = llm.generate_json(prompt)
    out = _clean(data)
    if explain:
        out["format"] = "explain"
    return out


def _strip_num(x) -> str:
    """'1. KEV zuerst' -> 'KEV zuerst' (die Nummer zeichnet das Panel selbst)."""
    return re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", str(x)).strip()


def _clean(s: dict) -> dict:
    scenes = []
    for sc in s.get("scenes", []):
        t = (sc.get("text") or "").strip()
        if not t:
            continue
        scenes.append({
            "text": t,
            "keyword": (sc.get("keyword") or "").strip()[:26],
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
        })
    s["scenes"] = scenes
    s["affected"] = [str(x)[:34] for x in (s.get("affected") or [])][:4]
    s["mitigations"] = [str(x)[:34] for x in (s.get("mitigations") or [])][:4]
    s["fixed"] = [str(x)[:34] for x in (s.get("fixed") or [])][:3]
    if s.get("ampel") not in ("rot", "gelb", "gruen"):
        s["ampel"] = "gelb"
    return s


def word_count(s: dict) -> int:
    return sum(len(sc["text"].split()) for sc in s.get("scenes", []))


def produce_scripts(topic: dict, candidates: list[dict], note: str = "", feedback: str = "",
                    previous: dict | None = None, log=print) -> dict:
    sources = gather_sources(topic, candidates)
    log(f"Quellen: {len(sources)} ({sum(1 for s in sources if not s['text'].startswith('[nicht'))} im Volltext)")
    reviews = []
    minimal = bool(feedback and previous)
    script = revise_minimal(previous, feedback, sources) if minimal else write_script(topic, sources, note)
    for _ in range(0 if minimal else 3):
        rev = critique(script)
        reviews.append({k: rev.get(k) for k in ("score", "hook_score", "issues")})
        log(f"Kritik: {rev.get('score')}/10, Hook {rev.get('hook_score')}/10")
        if rev.get("rewrite_needed") and isinstance(rev.get("improved"), dict) and rev["improved"].get("scenes"):
            script = _clean(rev["improved"])
        else:
            break
    if minimal:
        rev = critique(script)
        reviews.append({k: rev.get(k) for k in ("score", "hook_score", "issues")})
    fc = fact_check(script, sources)
    if not fc.get("all_ok") and isinstance(fc.get("corrected"), dict) and fc["corrected"].get("scenes"):
        script = _clean(fc["corrected"])
        fc2 = fact_check(script, sources)
        fc = {"claims": fc2.get("claims", []), "all_ok": fc2.get("all_ok"),
              "first_pass": fc.get("claims", []), "corrected": True}
    log(f"Faktencheck: {'ok' if fc.get('all_ok') else 'mit Hinweisen'} ({len(fc.get('claims', []))} Aussagen)")
    en = translate(script)
    return {"de": script, "en": en, "reviews": reviews, "factcheck": fc,
            "sources": [{"n": s["n"], "url": s["url"], "fulltext": not s["text"].startswith("[nicht")}
                        for s in sources]}
