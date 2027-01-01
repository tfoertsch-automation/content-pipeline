"""Etappe 1: tägliches Security Briefing mit Themenvorschlägen per Mail.

Aufruf: python -m pipeline.research   (FORCE=1 ignoriert die 5-Uhr-Prüfung)
"""
from __future__ import annotations

import html
import json
import re
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import explainers, llm, mailer, sources

BERLIN = ZoneInfo("Europe/Berlin")
ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"

AMPEL = {"rot": ("#e53935", "ROT – sofort handeln"), "gelb": ("#f5a623", "GELB – diese Woche"),
         "gruen": ("#2e9e5b", "GRÜN – Entwarnung / Wissen")}

PROMPT = """Du bist die Redaktion des Security-News-Kanals "Bitey" (ein Roboter-Käfer als Maskottchen).
Jeden Morgen erscheint ein 45–60-Sekunden-Short auf Deutsch und Englisch für IT- und Security-Leute.

Aufgabe: Wähle aus den KANDIDATEN die {n} besten Themen für das heutige Video aus und ordne sie nach Eignung.
Kriterien: echte Relevanz (aktiv ausgenutzt, viele Betroffene, verbreitete Produkte), Neuigkeitswert,
konkreter Handlungsbedarf, Story-Potenzial für einen starken Hook, und Publikums-Interesse: "community" zeigt,
ob Praktiker das Thema heute auf Reddit/Hacker News diskutieren (gutes Zeichen für Klicks, aber nie wichtiger als Relevanz). Mindestens ein Thema soll – wenn vorhanden –
OT/Industrie betreffen oder als solches markiert sein ("ot": true). Fasse Meldungen zum selben Vorfall zusammen.
Gibt es weniger als {n} brauchbare Kandidaten, ergänze zeitlose Grundlagenthemen (kind = "basics").

STRENGE REGELN:
- Verwende NUR Fakten aus den KANDIDATEN. Erfinde keine Zahlen, Versionen, Opfer oder Zitate.
- "sources" enthält ausschließlich URLs, die in den KANDIDATEN vorkommen.
- Ampel: "rot" = aktiv ausgenutzt oder kritisch mit breitem Einsatz -> sofort patchen;
  "gelb" = wichtig, zeitnah handeln; "gruen" = Entwarnung, Hype ohne echtes Risiko, oder Wissen.
- display (Brust-Display des Maskottchens): "kev" (in KEV-Katalog), "cve" (CVE-Nummer im Fokus),
  "alert" (Vorfall/Angriff), "ampel" (Patch-Aufruf), "shield" (Entwarnung/Wissen), "question" (Hype prüfen).
- Hooks: ein GANZER Satz mit 7–12 Wörtern (nie nur ein Wort), konkret, kein Clickbait; schon das erste Wort muss fesseln.

Zusätzlich erstellst du ein kurzes SECURITY-BRIEFING für den Morgen (für den Redakteur selbst):
- "lage": Gesamtlage heute ("rot" | "gelb" | "gruen")
- "summary_de": 2–3 Sätze Gesamtlage – was ist heute wirklich wichtig?
- "incidents": 3–6 VORFÄLLE BEI KONKRETEN UNTERNEHMEN oder Organisationen (z. B. Datenleck, Ransomware,
  ausgenutzte Lücke, Betrugswelle, IT-Ausfall durch Angriff), bevorzugt bekannte Firmen und DACH-Bezug.
  Je "company" (Name), "what_de" (max. 15 Wörter: was ist passiert), "impact_de" (max. 12 Wörter: wer/was betroffen,
  nur wenn in den Quellen genannt, sonst ""), "url" aus den KANDIDATEN, "ampel". Nur echte, in den Quellen belegte Fälle.
- "headlines": 4–6 WEITERE relevante Meldungen, die NICHT in topics oder incidents stehen
  (je "title_de" max. 10 Wörter, "note_de" max. 15 Wörter, "url" aus den KANDIDATEN, "ampel").

VIRALITÄTS-CHECK je Thema (du bist hier zusätzlich Viralitäts-Experte für YouTube Shorts mit Publikum OHNE IT-Wissen):
- "reach_de": max. 14 Wörter: wie verbreitet ist das Produkt/der Dienst und wer nutzt es (z. B. "steckt in fast
  jedem Firmennetz", "Nischen-Software für Industrieanlagen"). Hier darfst du dein Allgemeinwissen nutzen.
- "known_public": 1–10, wie bekannt Produkt/Firma bei normalen Leuten ist (WhatsApp 10, Fortinet 2).
- "known_it": 1–10, wie bekannt es bei IT-Leuten ist.
- "viral_score": 0–100, wie wahrscheinlich das Video viel geschaut und geteilt wird (Bekanntheit, Betroffenheit
  der Zuschauer selbst, Story/Emotion, Neuigkeit, "community"-Diskussion). Streng und ehrlich bewerten.
- "viral_why": max. 15 Wörter, der wichtigste Grund für den Wert.
- Weitere Bewertungen je 1–10: "news_score" (Neuigkeitswert – heute neu oder schon breit berichtet?),
  "viewer_impact" (betrifft es normale Leute PRIVAT – eigenes Handy, PC, Router, WhatsApp, Banking, Shopping,
  Smart Home? Privat = 8–10, nur über den Arbeitgeber = 3–5, nur Spezial-IT = 1–2), "story_score" (gibt es eine
  Geschichte mit Spannung: Täter, Opfer, Wendung?), "visual_score" (lässt es sich gut und einfach bebildern?),
  "action_score" (gibt es einen klaren Tipp, den Zuschauer sofort umsetzen können?).
- "strength_de": max. 12 Wörter, größte Stärke als Video. "weakness_de": max. 12 Wörter, größte Schwäche
  und wie man sie im Video ausgleicht.
Unter den Themen muss mindestens eines sein, das normale Leute privat betrifft (Verbraucher-Thema: Handy,
Messenger, Browser, Router, Online-Konten, Betrugsmasche), sofern es im Zeitraum eines gibt.
Ordne die Themen nach einer Mischung aus Relevanz und viral_score; ein sehr relevantes Thema mit niedriger
Viralität kommt nicht auf Platz 1, wenn ein fast genauso relevantes, deutlich virales Thema existiert.

ERKLÄRVIDEO (32–40 s, Format "Bitey erklärt", zeitlos, für Laien): "explainers" – GENAU 5 Vorschläge, beste zuerst.
Suche jeden Tag NEUE Konzepte, die zu heutigen Meldungen passen (z. B. "Was ist eine Deserialisierungs-Lücke?",
"Warum Router-Updates so wichtig sind"). Du darfst Vorschläge aus VORTAG_ERKLÄR oder BACKLOG übernehmen, aber nur,
wenn heute nichts Besseres da ist (dann deren "id" unverändert lassen). Je Vorschlag: "id" (neu: kurzer slug),
"title_de" (max. 9 Wörter), "title_en", "angle" (2 Sätze: was genau erklärt wird), "cves" (optional), "sources"
(URLs aus den KANDIDATEN; bei übernommenen deren Quellen), "viral_score" (0–100), "known_public" (1–10: wie viele
Laien betrifft/interessiert das Thema), "viral_why" (max. 15 Wörter).

Antworte als JSON:
{{"explainers": [{{"id": "...", "title_de": "...", "title_en": "...", "angle": "...", "cves": [], "sources": [],
   "viral_score": 70, "known_public": 6, "viral_why": "..."}}],
 "briefing": {{"lage": "...", "summary_de": "...",
   "incidents": [{{"company": "...", "what_de": "...", "impact_de": "...", "url": "https://...", "ampel": "gelb"}}],
   "headlines": [{{"title_de": "...", "note_de": "...", "url": "https://...", "ampel": "gelb"}}]}},
 "topics": [{{
  "rank": 1,
  "kind": "cve" | "event" | "basics",
  "ot": false,
  "title_de": "...", "title_en": "...",
  "yt_query": "2–4 Suchwörter, so wie Zuschauer auf YouTube danach suchen würden (z. B. 'iPhone AirDrop Lücke')",
  "vendor": "Hersteller/Produktfamilie in einem Wort, z. B. Apple, Microsoft, Google, Linux, Fortinet",
  "fix_version": "Version mit dem Fix laut Quellen, z. B. '27.3.1', sonst leer",
  "hook_de": "...", "hook_en": "...",
  "summary_de": "2–3 Sätze, was passiert ist und wer betroffen ist",
  "action_de": "1 Satz: was Zuschauer jetzt tun sollen",
  "why": "1 Satz: warum dieses Thema heute",
  "ampel": "rot" | "gelb" | "gruen",
  "display": "...",
  "cves": ["CVE-..."],
  "sources": ["https://..."],
  "confidence": "hoch" | "mittel" | "niedrig",
  "reach_de": "...", "known_public": 5, "known_it": 8, "viral_score": 60, "viral_why": "...",
  "news_score": 7, "viewer_impact": 5, "story_score": 6, "visual_score": 7, "action_score": 8,
  "strength_de": "...", "weakness_de": "..."
}}]}}

KANDIDATEN (JSON):
{cands}

VORTAG_ERKLÄR (gestern vorgeschlagen, nicht gewählt):
{yesterday}

BACKLOG (zeitlose Erklär-Themen):
{backlog}

ZUSCHAUER_WÜNSCHE (aus Kommentaren; der meistgewünschte MUSS einer der 5 Vorschläge sein, mit "from_viewers": true
und gern weit vorne – Zuschauer, die ihr Wunschthema sehen, kommentieren und teilen):
{wishes}
"""


def compact(c: dict, epss: dict, cvss: dict) -> dict:
    return {
        "id": c["id"], "kind": c["kind"], "score": c["score"],
        "kev": c["kev"],
        "epss": {cv: epss.get(cv) for cv in c["cves"] if cv in epss} or None,
        "cvss": {cv: cvss.get(cv) for cv in c["cves"] if cv in cvss} or None,
        "community": c.get("community") or None,
        "news": [{"source": i["source"], "title": i["title"], "summary": i["summary"][:350],
                  "url": i["url"], "published": i["published"]} for i in c["items"][:5]],
    }


def covered(local, days: int = 14) -> tuple[set, list[str]]:
    """CVEs und Titel, zu denen in den letzten Tagen schon ein Video entstanden ist (nicht nochmal vorschlagen)."""
    from datetime import timedelta
    cves, titles = set(), []
    for i in range(1, days + 1):
        dx = STATE / (local - timedelta(days=i)).strftime("%Y-%m-%d")
        tf, cf = dx / "topics.json", dx / "choice.json"
        if not (tf.exists() and cf.exists()):
            continue
        ch, tp = json.loads(cf.read_text()), json.loads(tf.read_text())
        if ch.get("skip") or not (dx / "production.json").exists():
            continue
        for t in tp.get("topics", []):
            if t.get("rank") in ch.get("ranks", []):
                cves |= set(t.get("cves") or [])
                titles.append(t.get("title_de", ""))
    from . import archiv  # dauerhaftes Archiv (übergebene + auf YouTube veröffentlichte Videos)
    a_cves, a_titles, _ = archiv.covered(30)
    return cves | a_cves, list(dict.fromkeys(titles + a_titles))


GEWICHTE = {"viral_score": (0.15, 100), "viewer_impact": (0.20, 10), "known_public": (0.10, 10),
            "likelihood": (0.10, 100), "story_score": (0.10, 10), "action_score": (0.10, 10),
            "demand_score": (0.15, 100),  # echte Nachfrage auf YouTube (Nachfrage-Agent, 25.12.)
            "news_score": (0.04, 10), "visual_score": (0.03, 10), "known_it": (0.03, 10)}
CONF_ABZUG = {"hoch": 0, "mittel": 5, "niedrig": 15}


VENDORS = {"apple": r"apple|iphone|ipad|ios\b|ipados|macos|\bmac\b|safari|airdrop|icloud",
           "microsoft": r"microsoft|windows|outlook|office|exchange|teams|azure|edge\b",
           "google": r"google|android|chrome|pixel|gmail", "linux": r"linux|ubuntu|debian|kernel",
           "fortinet": r"fortinet|fortigate|forti", "cisco": r"cisco", "samsung": r"samsung|galaxy",
           "meta": r"whatsapp|instagram|facebook|meta\b"}


def _vendor(text: str) -> str:
    low = text.lower()
    return next((v for v, rx in VENDORS.items() if re.search(rx, low)), "")


def recent_vendors(local, days: int = 7) -> dict:
    """Hersteller + Fix-Versionen der Bug-Videos der letzten Tage (gegen Themen-Wiederholung, z. B. 3× Apple 27.3.1)."""
    from datetime import timedelta
    from . import archiv
    since = (local - timedelta(days=days)).strftime("%Y-%m-%d")
    out: dict = {}
    for v in archiv.load()["videos"]:
        if v.get("kind") != "threat" or v.get("day", "") < since:
            continue
        text = f"{v.get('title_de', '')} {v.get('topic_title', '')}"
        fixed = []
        for f in sorted((STATE / v["day"]).glob("script_v*.json"))[-1:]:
            try:
                fixed = json.loads(f.read_text()).get("de", {}).get("fixed") or []
            except Exception:  # noqa: BLE001
                pass
        vend = _vendor(text + " " + " ".join(fixed))
        if vend:
            e = out.setdefault(vend, {"n": 0, "versions": set(), "titles": []})
            e["n"] += 1
            e["versions"] |= set(re.findall(r"\d+\.\d+(?:\.\d+)?", " ".join(fixed)))
            e["titles"].append(v.get("title_de", "")[:50])
    return out


def repeat_penalty(t: dict, recent: dict) -> tuple[int, str]:
    vend = _vendor(" ".join(str(t.get(k, "")) for k in ("vendor", "title_de", "summary_de", "yt_query")))
    e = recent.get(vend)
    if not e:
        return 0, ""
    fv = str(t.get("fix_version") or "")
    if fv and fv in e["versions"]:
        return 30, f"gleiches Update ({fv}) wie schon {e['n']}× diese Woche"
    return min(25, 10 * e["n"]), f"schon {e['n']}× {vend.capitalize()} in den letzten 7 Tagen"


def total_score(t: dict) -> int:
    """Gesamtscore 0–100 aus allen Kategorien (fest gewichtet, unabhängig von der Reihenfolge der KI).
    Fehlende Werte zählen neutral (50 %), unsichere Faktenlage gibt Abzug."""
    s = 0.0
    for k, (w, top) in GEWICHTE.items():
        v = (t.get("likelihood") or {}).get("pct") if k == "likelihood" else t.get(k)
        try:
            r = max(0.0, min(1.0, float(v) / top))
        except (TypeError, ValueError):
            r = 0.5
        s += w * r
    return max(0, round(s * 100) - CONF_ABZUG.get(t.get("confidence", "mittel"), 5))


def likelihood(t: dict, top: list[dict]) -> dict:
    """Eintrittswahrscheinlichkeit aus Daten statt KI: KEV = wird bereits ausgenutzt, sonst höchster EPSS-Wert."""
    cves = set(t.get("cves") or [])
    kev = any(c.get("kev") and set(c.get("kev", {}).get("cves", []) or [c["kev"].get("cve")]) & cves for c in top)
    vals = [v for c in top for cv, v in (c.get("epss") or {}).items() if cv in cves and v is not None]
    if kev:
        return {"label": "wird bereits aktiv ausgenutzt (CISA KEV)", "pct": 100}
    if vals:
        p = round(max(vals) * 100, 1)
        return {"label": f"{p:g} % Ausnutzung in den nächsten 30 Tagen (EPSS)", "pct": p}
    return {"label": "keine Messung (kein CVE oder noch keine EPSS-Daten)", "pct": None}


def _meter(label: str, val, top: int) -> str:
    if val in (None, ""):
        return ""
    try:
        v = float(val)
    except (TypeError, ValueError):
        return ""
    col = "#2e9e5b" if v / top >= 0.75 else ("#f5a623" if v / top >= 0.5 else "#e53935")
    return (f'<td style="padding:4px 6px;text-align:center;background:#f1f5f9;border-radius:6px">'
            f'<div style="font-size:17px;font-weight:bold;color:{col}">{v:g}<span style="font-size:11px;color:#889">/{top}</span></div>'
            f'<div style="font-size:11px;color:#5f7891">{label}</div></td>')


def _badge(ampel: str, label: str | None = None) -> str:
    col, txt = AMPEL.get(ampel, AMPEL["gelb"])
    return (f'<span style="background:{col};color:#fff;border-radius:4px;padding:2px 8px;'
            f'font-size:12px;font-weight:bold">{html.escape(label or txt)}</span>')


def _vp(k: dict) -> str:
    v, p = (k.get("vendor") or "").strip(), (k.get("product") or "").strip()
    return v if not p or p.lower() == v.lower() else (p if p.lower().startswith(v.lower()) else f"{v} {p}")


def _h2(title: str) -> str:
    return (f'<div style="font-size:13px;letter-spacing:1px;color:#5f7891;font-weight:bold;'
            f'margin:22px 0 8px;border-bottom:2px solid #39ff88;padding-bottom:4px">{title}</div>')


def render_mail(day: str, token: str, topics: list[dict], stats: dict,
                briefing: dict | None = None, kev: list[dict] | None = None,
                explain_opts: list[dict] | None = None, teil2: list[dict] | None = None) -> tuple[str, str]:
    briefing, kev = briefing or {}, kev or []
    lage = briefing.get("lage", "gelb")
    lage_txt = {"rot": "ROT", "gelb": "GELB", "gruen": "GRÜN"}.get(lage, "GELB")
    text = [f"Bitey Security Briefing {day}", f"Lage: {lage_txt}", briefing.get("summary_de", ""), ""]

    # --- Lage auf einen Blick
    parts = [_h2("LAGE AUF EINEN BLICK"),
             f'<div style="font-size:15px;line-height:1.45">{html.escape(briefing.get("summary_de", ""))}</div>',
             '<table style="width:100%;margin-top:10px;border-collapse:separate;border-spacing:6px 0"><tr>']
    for val, lab in ((stats["kev"], "neu im KEV-Katalog"), (stats["items"], "Meldungen geprüft"),
                     (len(topics), "Video-Themen")):
        parts.append(f'<td style="background:#f1f5f9;border-radius:6px;padding:8px;text-align:center">'
                     f'<div style="font-size:22px;font-weight:bold;color:#0d1b2a">{val}</div>'
                     f'<div style="font-size:12px;color:#5f7891">{lab}</div></td>')
    parts.append("</tr></table>")

    # --- KEV-Tabelle (direkt aus CISA-Daten, ohne KI)
    if kev:
        parts.append(_h2("NEU IM KEV-KATALOG (AKTIV AUSGENUTZT)"))
        parts.append('<table style="width:100%;border-collapse:collapse;font-size:13px">'
                     '<tr style="color:#5f7891;text-align:left"><th style="padding:4px">CVE</th>'
                     '<th style="padding:4px">Hersteller / Produkt</th><th style="padding:4px">Ransomware</th>'
                     '<th style="padding:4px">CISA-Frist</th></tr>')
        text.append("Neu im KEV-Katalog:")
        for k in kev[:12]:
            rw = "ja" if (k.get("ransomware") or "").lower() == "known" else "–"
            rw_html = '<b style="color:#e53935">ja</b>' if rw == "ja" else "–"
            parts.append(f'<tr style="border-top:1px solid #e3e8ee"><td style="padding:5px 4px;white-space:nowrap">'
                         f'<a href="{html.escape(k["url"])}" style="color:#1565c0">{html.escape(k["cve"])}</a></td>'
                         f'<td style="padding:5px 4px">{html.escape(_vp(k))}</td>'
                         f'<td style="padding:5px 4px">{rw_html}</td>'
                         f'<td style="padding:5px 4px;white-space:nowrap">{html.escape(k.get("due_date") or "")}</td></tr>')
            text.append(f"- {k['cve']} {k.get('vendor','')} {k.get('product','')} (Frist {k.get('due_date','')})")
        parts.append("</table>")
        text.append("")

    # --- Vorfälle bei Unternehmen
    inc = [i for i in (briefing.get("incidents") or []) if i.get("company")]
    if inc:
        parts.append(_h2("VORFÄLLE BEI UNTERNEHMEN"))
        text.append("Vorfälle bei Unternehmen:")
        for i in inc[:6]:
            col = AMPEL.get(i.get("ampel", "gelb"), AMPEL["gelb"])[0]
            link = (f' <a href="{html.escape(i["url"])}" style="color:#1565c0;font-size:12px">Quelle</a>'
                    if i.get("url") else "")
            impact = (f'<br><span style="font-size:12px;color:#667">Betroffen: {html.escape(i["impact_de"])}</span>'
                      if i.get("impact_de") else "")
            parts.append(f'<table style="width:100%;margin:6px 0;border-collapse:collapse"><tr>'
                         f'<td style="width:120px;vertical-align:top;padding:6px 8px;background:#0d1b2a;color:#fff;'
                         f'font-weight:bold;font-size:13px;border-left:5px solid {col};border-radius:4px">'
                         f'{html.escape(i["company"])}</td>'
                         f'<td style="vertical-align:top;padding:4px 10px;font-size:14px">'
                         f'{html.escape(i.get("what_de", ""))}{link}{impact}</td></tr></table>')
            text.append(f"- {i['company']}: {i.get('what_de','')} {i.get('url','')}")
        text.append("")

    # --- Weitere Meldungen
    heads = briefing.get("headlines") or []
    if heads:
        parts.append(_h2("WEITERE MELDUNGEN"))
        text.append("Weitere Meldungen:")
        for h in heads[:6]:
            num = f'<span style="background:#0b1a2a;color:#fff;border-radius:4px;padding:1px 7px;margin-right:6px">{h["rank"]}</span>' if h.get("rank") else ""
            col = AMPEL.get(h.get("ampel", "gelb"), AMPEL["gelb"])[0]
            link = (f' <a href="{html.escape(h["url"])}" style="color:#1565c0;font-size:12px">Quelle</a>'
                    if h.get("url") else "")
            parts.append(f'<div style="margin:6px 0;padding-left:10px;border-left:4px solid {col}">'
                         f'{num}<b>{html.escape(h.get("title_de", ""))}</b>{link}<br>'
                         f'<span style="font-size:13px;color:#445">{html.escape(h.get("note_de", ""))}</span></div>')
            text.append(f"{str(h['rank']) + '.' if h.get('rank') else '-'} {h.get('title_de','')}: {h.get('note_de','')} {h.get('url','')}")
        text.append("")

    # --- Themenauswahl
    parts.append(_h2("THEMEN FÜR DAS VIDEO – BITTE WÄHLEN"))
    for r in (teil2 or []):  # Nachfrage-Agent: eigene Erfolge fortsetzen
        parts.append(f'<div style="background:#fff7e0;border-left:4px solid #f5a623;padding:8px 12px;margin:8px 0;font-size:14px">'
                     f'🔁 <b>Teil 2 empfohlen:</b> „{html.escape(r["title"][:80])}“ ({r["lang"].upper()}) läuft '
                     f'{r["factor"]}× besser als deine anderen Videos ({r["views"]} Aufrufe). Für eine Fortsetzung in Telegram: '
                     f'<code>/wunsch Teil 2: {html.escape(r["title"][:50])}</code></div>')
    parts.append('<p style="font-size:12px;color:#667;margin:2px 0">Sortiert nach <b>Gesamtscore</b> (fest gewichtet): '
                 'Viralität 20 % · betrifft Zuschauer privat 20 % · bekannt bei Laien 15 % · Eintrittswahrscheinlichkeit 10 % · '
                 'Story 10 % · klarer Tipp 10 % · Neuigkeit 5 % · bebilderbar 5 % · bekannt in der IT 5 %; '
                 'Abzug bei unsicherer Faktenlage.</p>')
    parts.append('<p style="font-size:14px;margin:4px 0 6px"><b>Antworte einfach auf diese Mail</b> mit der Nummer, '
                 'z.&nbsp;B. <code>2</code> oder <code>Thema 2 – Fokus Fortinet</code>. Mit <code>nix</code> '
                 'fällt das Video heute aus.</p><table style="width:100%;border-collapse:collapse">')
    text += ["Themen für das Video (antworte mit der Nummer):", ""]
    shown_extra = False
    for t in topics:
        if t.get("extra") and not shown_extra:
            shown_extra = True
            parts.append('<tr><td style="padding:18px 0 4px"><div style="font-size:16px;font-weight:bold;color:#0b1a2a">'
                         'WEITERE THEMEN – AUCH WÄHLBAR</div><div style="font-size:12px;color:#667">Genauso bewertet, '
                         'nur mit niedrigerem Gesamtscore. Einfach mit der Nummer antworten.</div></td></tr>')
            text += ["", "Weitere Themen (auch wählbar):"]
        src = " · ".join(f'<a href="{html.escape(u)}" style="color:#1565c0">Quelle {i+1}</a>'
                         for i, u in enumerate(t.get("sources", [])[:4]))
        tags = (["OT"] if t.get("ot") else []) + (["Grundlagen"] if t.get("kind") == "basics" else []) \
            + t.get("cves", [])[:3]
        tag_html = " ".join(f'<span style="background:#eef2f6;border-radius:4px;padding:1px 6px;font-size:12px">'
                            f'{html.escape(x)}</span>' for x in tags)
        parts.append(f"""
<tr><td style="padding:14px 0;border-bottom:1px solid #e3e8ee">
  <div style="font-size:13px;color:#667">THEMA {t['rank']} · Vertrauen: {html.escape(t.get('confidence',''))}
    <span style="float:right;background:{'#2e9e5b' if t.get('total_score', 0) >= 70 else '#f5a623' if t.get('total_score', 0) >= 55 else '#e53935'};color:#fff;border-radius:6px;padding:3px 9px;font-size:15px;font-weight:bold">Gesamt {t.get('total_score', '–')}/100</span></div>
  <div style="font-size:18px;font-weight:bold;margin:4px 0">{html.escape(t.get('title_de',''))}</div>
  <div style="font-size:13px;color:#667;margin-bottom:6px">EN: {html.escape(t.get('title_en',''))}</div>
  <div>{_badge(t.get('ampel','gelb'))} {tag_html}</div>
  <div style="margin:8px 0;padding:8px 10px;background:#0d1b2a;color:#39ff88;border-radius:6px;font-family:monospace">Hook: {html.escape(t.get('hook_de',''))}</div>
  <div style="margin:6px 0">{html.escape(t.get('summary_de',''))}</div>
  <div style="margin:6px 0"><b>Tipp:</b> {html.escape(t.get('action_de',''))}</div>
  <div style="font-size:13px;color:#667">Warum heute: {html.escape(t.get('why',''))}</div>{f'<div style="font-size:13px;color:#b26a00">🔁 Abzug für Wiederholung: {html.escape(t["repeat"])}</div>' if t.get("repeat") else ""}
  <div style="margin:8px 0 2px;padding:8px;border:1px solid #e3e8ee;border-radius:6px">
    <div style="font-size:11px;letter-spacing:1px;color:#5f7891;font-weight:bold">BEWERTUNG &amp; VIRALITÄTS-CHECK</div>
    <table style="width:100%;border-collapse:separate;border-spacing:4px 4px"><tr>
      {_meter("Viralität", t.get("viral_score"), 100)}{_meter("bekannt bei Laien", t.get("known_public"), 10)}{_meter("bekannt in der IT", t.get("known_it"), 10)}
    </tr><tr>
      {_meter("Neuigkeit", t.get("news_score"), 10)}{_meter("betrifft Zuschauer", t.get("viewer_impact"), 10)}{_meter("Story", t.get("story_score"), 10)}
    </tr><tr>
      {_meter("Bebilderbar", t.get("visual_score"), 10)}{_meter("klarer Tipp", t.get("action_score"), 10)}{_meter("Nachfrage YouTube", t.get("demand_score"), 100) if t.get("demand_score") is not None else "<td></td>"}
    </tr></table>
    <div style="font-size:13px"><b>Verbreitung:</b> {html.escape(t.get('reach_de',''))}</div>
    <div style="font-size:13px"><b>Eintrittswahrscheinlichkeit:</b> {html.escape((t.get('likelihood') or {}).get('label',''))}</div>
    <div style="font-size:12px;color:#667">{html.escape(t.get('viral_why',''))}</div>
    <div style="font-size:13px;margin-top:4px">💪 <b>Stärke:</b> {html.escape(t.get('strength_de',''))}</div>
    <div style="font-size:13px">🔧 <b>Schwäche:</b> {html.escape(t.get('weakness_de',''))}</div>
  </div>
  <div style="font-size:13px;margin-top:4px">{src}</div>
</td></tr>""")
        text += [f"{t['rank']}. {t.get('title_de','')} [{t.get('ampel','')}] · GESAMT {t.get('total_score','?')}/100 · Viralität {t.get('viral_score','?')}/100 · "
                 f"Laien {t.get('known_public','?')}/10 · {(t.get('likelihood') or {}).get('label','')}",
                 f"   Verbreitung: {t.get('reach_de','')}",
                 f"   Neuigkeit {t.get('news_score','?')} · betrifft Zuschauer {t.get('viewer_impact','?')} · Story "
                 f"{t.get('story_score','?')} · Bebilderbar {t.get('visual_score','?')} · Tipp {t.get('action_score','?')} (je /10)",
                 f"   Stärke: {t.get('strength_de','')} | Schwäche: {t.get('weakness_de','')}",
                 f"   Hook: {t.get('hook_de','')}", f"   {t.get('summary_de','')}",
                 "   " + " ".join(t.get("sources", [])[:3]), ""]
    parts.append("</table>")

    # --- Erklärvideo
    if explain_opts:
        parts.append(_h2("ERKLÄRVIDEO FÜR DEN NACHMITTAG – BUCHSTABE WÄHLEN"))
        dflt = explainers.default_letter()
        parts.append('<p style="font-size:14px;margin:4px 0 8px">Gib den Buchstaben mit an, z.&nbsp;B. '
                     f'<code>2 B</code>. Ohne Buchstaben nehme ich <b>{dflt}</b>, mit <code>ohne</code> gibt es heute keins.</p>')
        text += [f"Erklärvideo (Buchstabe mit angeben, z. B. '2 B'; ohne Angabe = {explainers.default_letter()}):", ""]
        for o in explain_opts:
            tag = {"vortag": "vom Vortag", "backlog": "aus der Themenliste"}.get(o.get("origin"), "neu heute")
            if o.get("from_viewers"):
                tag = "💬 von Zuschauern gewünscht · " + tag
            if o.get("total_score") is not None:
                tag = f"GESAMT {o['total_score']}/100 · " + tag
            if o.get("viral_score") is not None:
                tag += f" · Viralität {o['viral_score']}/100 · Laien-Interesse {o.get('known_public', '?')}/10"
            parts.append(f'<table style="width:100%;margin:6px 0;border-collapse:collapse"><tr>'
                         f'<td style="width:44px;vertical-align:top;background:#0b3a5a;color:#7fd6ff;font-weight:bold;'
                         f'font-size:22px;text-align:center;border-radius:6px;padding:6px 0">{o["letter"]}</td>'
                         f'<td style="vertical-align:top;padding:2px 10px"><b>{html.escape(o.get("title_de", ""))}</b> '
                         f'<span style="font-size:12px;color:#667">· {tag}</span><br>'
                         f'<span style="font-size:13px;color:#445">{html.escape(o.get("angle", ""))}</span>'
                         + (f'<br><span style="font-size:12px;color:#667">{html.escape(o["viral_why"])}</span>' if o.get("viral_why") else "")
                         + '</td></tr></table>')
            text.append(f"{o['letter']}. {o.get('title_de','')} ({tag}) – {o.get('angle','')}")
        text.append("")
    if stats.get("errors"):
        parts.append('<div style="font-size:12px;color:#a66;margin-top:12px">Nicht erreichbar: '
                     + html.escape("; ".join(stats["errors"])) + "</div>")

    body = f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;color:#1b2a3a">
<div style="background:#0d1b2a;color:#e8eef4;padding:14px 16px;border-radius:8px">
  <table style="width:100%"><tr><td>
    <div style="font-size:12px;letter-spacing:2px;color:#39ff88;font-weight:bold">BITEY · SECURITY BRIEFING</div>
    <div style="font-size:20px;font-weight:bold;color:#e8eef4">{day}</div></td>
  <td style="text-align:right;vertical-align:middle">{_badge(lage, "LAGE: " + lage_txt)}</td></tr></table>
</div>
{''.join(parts)}
<div style="font-size:11px;color:#99a;margin-top:16px">{token} · Modell: {html.escape(stats.get('model',''))} ·
Quellen: CISA KEV, CISA Advisories, BSI/CERT-Bund, heise, BleepingComputer, The Hacker News, SecurityWeek, FIRST EPSS, NVD</div>
</div>"""
    return body, "\n".join(text)


def write_state(day: str, name: str, data) -> None:
    d = STATE / day
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    now = datetime.now(timezone.utc)
    local = now.astimezone(BERLIN)
    if os.environ.get("FORCE") != "1" and not 4 <= local.hour <= 11:  # GitHub verschiebt Läufe teils um Stunden
        print(f"Ungewöhnliche Uhrzeit ({local:%H:%M}) – übersprungen.")
        return 0
    if (STATE / local.strftime("%Y-%m-%d") / "topics.json").exists() and os.environ.get("RESEND") != "1":
        print("Briefing für heute schon verschickt – übersprungen (keine Doppelmail).")
        return 0
    from . import settings
    if settings.paused(local.date()) and os.environ.get("FORCE") != "1":
        print("Pause aktiv (/pause) – kein Briefing heute.")
        return 0
    preview = os.environ.get("PREVIEW") == "1"
    day = local.strftime("%Y-%m-%d") if not preview else "preview"
    token = f"[BITEY-{local:%Y-%m-%d}]" if not preview else f"[KEV-PREVIEW-{local:%H%M}]"
    status = {"stage": "research", "day": day, "started": now.isoformat(), "ok": False}
    try:
        since = now - timedelta(hours=30)
        kev, kev_err = sources.fetch_kev(since)
        items, errors = sources.fetch_feeds(since)
        if kev_err:
            errors.append(kev_err)
        community, c_err = sources.fetch_community()
        errors += c_err
        cands = sources.build_candidates(kev, items)
        done_cves, done_titles = covered(local)
        before = len(cands)
        cands = [c for c in cands if not (set(c.get("cves") or []) & done_cves)]
        if before - len(cands):
            print(f"{before - len(cands)} Kandidaten ausgeschlossen – dazu gab es schon ein Video")
        for c in cands:
            sources.score(c, {}, {})
        cands.sort(key=lambda c: c["score"], reverse=True)
        cve_list = [cv for c in cands[:40] for cv in c["cves"]]
        epss = sources.fetch_epss(cve_list)
        top_cves = [cv for c in cands[:10] for cv in c["cves"]][:6]
        cvss = sources.fetch_cvss(top_cves)
        for c in cands:
            sources.score(c, epss, cvss, community)
        cands.sort(key=lambda c: c["score"], reverse=True)
        top = [compact(c, epss, cvss) for c in cands[:32]]
        write_state(day, "candidates.json", top)

        n = 8  # 4 Hauptthemen + 4 weitere, alle voll bewertet
        yest_opts = explainers.yesterday_leftovers(local)
        backlog = explainers.next_backlog(5)
        try:
            from . import comments
            comments.collect()  # neue Kommentare holen, Wünsche fließen in die Erklär-Vorschläge
            wishes = [w["topic"] + (f" ({w['count']}×)" if w.get("count", 1) > 1 else "") for w in comments.open_wishes()[:5]]
        except Exception as e:  # noqa: BLE001
            print("Kommentar-Agent:", str(e)[:120])
            wishes = []
        result, model = llm.generate_json(PROMPT.format(
            n=n, cands=json.dumps(top, ensure_ascii=False) + (
                "\n\nBEREITS ALS VIDEO BEHANDELT (dasselbe Produkt nur vorschlagen, wenn es eine NEUE, schwerere Lücke "
                "ist – dann im \"why\" sagen, was neu ist): " + json.dumps(done_titles, ensure_ascii=False)
                if done_titles else ""),
            yesterday=json.dumps([{k: o.get(k) for k in ("id", "title_de", "title_en", "angle", "sources", "viral_score")}
                                  for o in yest_opts], ensure_ascii=False) or "[]",
            backlog=json.dumps([{k: o.get(k) for k in ("id", "title_de", "angle")} for o in backlog], ensure_ascii=False),
            wishes=json.dumps(wishes, ensure_ascii=False) if wishes else "(noch keine)"))
        topics = result.get("topics", [])[:8]
        briefing = result.get("briefing") or {}
        allowed = {i["url"] for c in top for i in c["news"]} | {c["kev"]["url"] for c in top if c.get("kev")}
        for i, t in enumerate(topics, 1):
            t["rank"] = i
            t["sources"] = [u for u in t.get("sources", []) if u in allowed]  # keine erfundenen Links
        for h in (briefing.get("headlines", []) or []) + (briefing.get("incidents", []) or []):
            if h.get("url") not in allowed:
                h["url"] = ""
        try:  # Nachfrage-Agent: wie viele Leute schauen gerade Videos zu diesem Thema? (Ausreißer = 🔥)
            from . import nachfrage
            nachfrage.annotate(topics)
            teil2 = nachfrage.teil2()
        except Exception as e:  # noqa: BLE001
            print("Nachfrage-Agent:", str(e)[:120])
            teil2 = []
        try:
            recent = recent_vendors(local)
        except Exception as e:  # noqa: BLE001
            print("Wiederholungs-Check:", e)
            recent = {}
        for t in topics:
            t["likelihood"] = likelihood(t, top)
            t["total_score"] = total_score(t)
            pen, why = repeat_penalty(t, recent)
            if pen:  # Abwechslung: nicht jeden Tag dasselbe Hersteller-Update (26.12.: 3× Apple 27.3.1)
                t["total_score"] = max(0, t["total_score"] - pen)
                t["repeat"] = why
        topics.sort(key=lambda t: -t["total_score"])
        for i, t in enumerate(topics, 1):
            t["rank"] = i
        for t in topics[4:]:
            t["extra"] = True  # weitere Themen: kompakt in der Mail, aber genauso bewertet und wählbar
        explain_opts = explainers.pick(result.get("explainers") or [], yest_opts, backlog, allowed)
        write_state(day, "topics.json", {"token": token, "model": model, "topics": topics,
                                         "briefing": briefing, "kev": kev, "explainers": explain_opts, "teil2": teil2})

        stats = {"kev": len(kev), "items": len(items), "cands": len(cands), "errors": errors, "model": model}
        html_body, text_body = render_mail(local.strftime("%d.%m.%Y"), token, topics, stats, briefing, kev,
                                            explain_opts, teil2=teil2)
        lage = {"rot": "ROT", "gelb": "GELB", "gruen": "GRÜN"}.get(briefing.get("lage", ""), "")
        mailer.send_html(f"{token} Security Briefing{' · Lage ' + lage if lage else ''} – Themen wählen",
                         html_body, text_body)
        status.update(ok=True, kev=len(kev), items=len(items), candidates=len(cands),
                      topics=[t.get("title_de") for t in topics], model=model, source_errors=errors)
        try:  # einmal pro Woche: Vorbild-Analyse erfolgreicher Security-Shorts (nach der Mail, verzögert sie nicht)
            from . import vorbild
            vorbild.run()
        except Exception as e:  # noqa: BLE001
            print("Vorbild-Agent:", e)
        try:
            from . import plan
            plan.refresh()  # neuer Tag: Plan mit den heutigen Terminen neu anheften
        except Exception as e:  # noqa: BLE001
            print("Upload-Plan:", e)
        return 0
    except Exception as e:  # noqa: BLE001
        status["error"] = llm.redact(f"{type(e).__name__}: {e}")
        status["trace"] = llm.redact(traceback.format_exc()[-2000:])
        status["models_available"] = llm.AVAILABLE[:40]
        print(status["trace"], file=sys.stderr)
        return 1
    finally:
        status["finished"] = datetime.now(timezone.utc).isoformat()
        (STATE / "status").mkdir(parents=True, exist_ok=True)
        (STATE / "status" / ("preview.json" if os.environ.get("PREVIEW") == "1" else "research.json")).write_text(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
