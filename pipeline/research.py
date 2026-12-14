"""Etappe 1: tägliches Security Briefing mit Themenvorschlägen per Mail.

Aufruf: python -m pipeline.research   (FORCE=1 ignoriert die 5-Uhr-Prüfung)
"""
from __future__ import annotations

import html
import json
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
- Hooks: max. 12 Wörter, konkret, kein Clickbait, das erste Wort muss fesseln.

Zusätzlich erstellst du ein kurzes SECURITY-BRIEFING für den Morgen (für den Redakteur selbst):
- "lage": Gesamtlage heute ("rot" | "gelb" | "gruen")
- "summary_de": 2–3 Sätze Gesamtlage – was ist heute wirklich wichtig?
- "incidents": 3–6 VORFÄLLE BEI KONKRETEN UNTERNEHMEN oder Organisationen (z. B. Datenleck, Ransomware,
  ausgenutzte Lücke, Betrugswelle, IT-Ausfall durch Angriff), bevorzugt bekannte Firmen und DACH-Bezug.
  Je "company" (Name), "what_de" (max. 15 Wörter: was ist passiert), "impact_de" (max. 12 Wörter: wer/was betroffen,
  nur wenn in den Quellen genannt, sonst ""), "url" aus den KANDIDATEN, "ampel". Nur echte, in den Quellen belegte Fälle.
- "headlines": 4–6 WEITERE relevante Meldungen, die NICHT in topics oder incidents stehen
  (je "title_de" max. 10 Wörter, "note_de" max. 15 Wörter, "url" aus den KANDIDATEN, "ampel").

Zusätzlich: "explainer_of_day" – ein Erklärvideo-Thema (75–95 s, Format "Bitey erklärt"), das das KONZEPT hinter
dem stärksten heutigen Thema erklärt (z. B. "Was ist eine Deserialisierungs-Lücke?"), zeitlos verständlich.
Je "title_de" (max. 9 Wörter), "title_en", "angle" (2 Sätze: was genau erklärt wird), "cves" (Bezug, optional),
"sources" (URLs aus den KANDIDATEN, die das Konzept belegen).

Antworte als JSON:
{{"explainer_of_day": {{"title_de": "...", "title_en": "...", "angle": "...", "cves": [], "sources": []}},
 "briefing": {{"lage": "...", "summary_de": "...",
   "incidents": [{{"company": "...", "what_de": "...", "impact_de": "...", "url": "https://...", "ampel": "gelb"}}],
   "headlines": [{{"title_de": "...", "note_de": "...", "url": "https://...", "ampel": "gelb"}}]}},
 "topics": [{{
  "rank": 1,
  "kind": "cve" | "event" | "basics",
  "ot": false,
  "title_de": "...", "title_en": "...",
  "hook_de": "...", "hook_en": "...",
  "summary_de": "2–3 Sätze, was passiert ist und wer betroffen ist",
  "action_de": "1 Satz: was Zuschauer jetzt tun sollen",
  "why": "1 Satz: warum dieses Thema heute",
  "ampel": "rot" | "gelb" | "gruen",
  "display": "...",
  "cves": ["CVE-..."],
  "sources": ["https://..."],
  "confidence": "hoch" | "mittel" | "niedrig"
}}]}}

KANDIDATEN (JSON):
{cands}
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
                explain_opts: list[dict] | None = None) -> tuple[str, str]:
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
            col = AMPEL.get(h.get("ampel", "gelb"), AMPEL["gelb"])[0]
            link = (f' <a href="{html.escape(h["url"])}" style="color:#1565c0;font-size:12px">Quelle</a>'
                    if h.get("url") else "")
            parts.append(f'<div style="margin:6px 0;padding-left:10px;border-left:4px solid {col}">'
                         f'<b>{html.escape(h.get("title_de", ""))}</b>{link}<br>'
                         f'<span style="font-size:13px;color:#445">{html.escape(h.get("note_de", ""))}</span></div>')
            text.append(f"- {h.get('title_de','')}: {h.get('note_de','')} {h.get('url','')}")
        text.append("")

    # --- Themenauswahl
    parts.append(_h2("THEMEN FÜR DAS VIDEO – BITTE WÄHLEN"))
    parts.append('<p style="font-size:14px;margin:4px 0 6px"><b>Antworte einfach auf diese Mail</b> mit der Nummer, '
                 'z.&nbsp;B. <code>2</code> oder <code>Thema 2 – Fokus Fortinet</code>. Mit <code>nix</code> '
                 'fällt das Video heute aus.</p><table style="width:100%;border-collapse:collapse">')
    text += ["Themen für das Video (antworte mit der Nummer):", ""]
    for t in topics:
        src = " · ".join(f'<a href="{html.escape(u)}" style="color:#1565c0">Quelle {i+1}</a>'
                         for i, u in enumerate(t.get("sources", [])[:4]))
        tags = (["OT"] if t.get("ot") else []) + (["Grundlagen"] if t.get("kind") == "basics" else []) \
            + t.get("cves", [])[:3]
        tag_html = " ".join(f'<span style="background:#eef2f6;border-radius:4px;padding:1px 6px;font-size:12px">'
                            f'{html.escape(x)}</span>' for x in tags)
        parts.append(f"""
<tr><td style="padding:14px 0;border-bottom:1px solid #e3e8ee">
  <div style="font-size:13px;color:#667">THEMA {t['rank']} · Vertrauen: {html.escape(t.get('confidence',''))}</div>
  <div style="font-size:18px;font-weight:bold;margin:4px 0">{html.escape(t.get('title_de',''))}</div>
  <div style="font-size:13px;color:#667;margin-bottom:6px">EN: {html.escape(t.get('title_en',''))}</div>
  <div>{_badge(t.get('ampel','gelb'))} {tag_html}</div>
  <div style="margin:8px 0;padding:8px 10px;background:#0d1b2a;color:#39ff88;border-radius:6px;font-family:monospace">Hook: {html.escape(t.get('hook_de',''))}</div>
  <div style="margin:6px 0">{html.escape(t.get('summary_de',''))}</div>
  <div style="margin:6px 0"><b>Tipp:</b> {html.escape(t.get('action_de',''))}</div>
  <div style="font-size:13px;color:#667">Warum heute: {html.escape(t.get('why',''))}</div>
  <div style="font-size:13px;margin-top:4px">{src}</div>
</td></tr>""")
        text += [f"{t['rank']}. {t.get('title_de','')} [{t.get('ampel','')}]",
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
            tag = "passend zu heute" if o.get("id") == "tagesbezug" else "aus der Themenliste"
            parts.append(f'<table style="width:100%;margin:6px 0;border-collapse:collapse"><tr>'
                         f'<td style="width:44px;vertical-align:top;background:#0b3a5a;color:#7fd6ff;font-weight:bold;'
                         f'font-size:22px;text-align:center;border-radius:6px;padding:6px 0">{o["letter"]}</td>'
                         f'<td style="vertical-align:top;padding:2px 10px"><b>{html.escape(o.get("title_de", ""))}</b> '
                         f'<span style="font-size:12px;color:#667">· {tag}</span><br>'
                         f'<span style="font-size:13px;color:#445">{html.escape(o.get("angle", ""))}</span></td></tr></table>')
            text.append(f"{o['letter']}. {o.get('title_de','')} – {o.get('angle','')}")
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

        n = 4
        result, model = llm.generate_json(PROMPT.format(n=n, cands=json.dumps(top, ensure_ascii=False)))
        topics = result.get("topics", [])[:5]
        briefing = result.get("briefing") or {}
        eod = result.get("explainer_of_day") or {}
        if eod:
            eod["id"] = "tagesbezug"
        allowed = {i["url"] for c in top for i in c["news"]} | {c["kev"]["url"] for c in top if c.get("kev")}
        for i, t in enumerate(topics, 1):
            t["rank"] = i
            t["sources"] = [u for u in t.get("sources", []) if u in allowed]  # keine erfundenen Links
        for h in (briefing.get("headlines", []) or []) + (briefing.get("incidents", []) or []):
            if h.get("url") not in allowed:
                h["url"] = ""
        if eod:
            eod["sources"] = [u for u in eod.get("sources", []) if u in allowed]
        explain_opts = explainers.options(eod)
        write_state(day, "topics.json", {"token": token, "model": model, "topics": topics,
                                         "briefing": briefing, "kev": kev, "explainers": explain_opts})

        stats = {"kev": len(kev), "items": len(items), "cands": len(cands), "errors": errors, "model": model}
        html_body, text_body = render_mail(local.strftime("%d.%m.%Y"), token, topics, stats, briefing, kev,
                                            explain_opts)
        lage = {"rot": "ROT", "gelb": "GELB", "gruen": "GRÜN"}.get(briefing.get("lage", ""), "")
        mailer.send_html(f"{token} Security Briefing{' · Lage ' + lage if lage else ''} – Themen wählen",
                         html_body, text_body)
        status.update(ok=True, kev=len(kev), items=len(items), candidates=len(cands),
                      topics=[t.get("title_de") for t in topics], model=model, source_errors=errors)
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
