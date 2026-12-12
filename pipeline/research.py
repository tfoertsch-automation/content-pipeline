"""Etappe 1: tägliche Recherche -> Themenvorschläge per Mail.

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

from . import llm, mailer, sources

BERLIN = ZoneInfo("Europe/Berlin")
ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"

AMPEL = {"rot": ("#e53935", "ROT – sofort handeln"), "gelb": ("#f5a623", "GELB – diese Woche"),
         "gruen": ("#2e9e5b", "GRÜN – Entwarnung / Wissen")}

PROMPT = """Du bist die Redaktion des Security-News-Kanals "KEV" (ein Roboter-Käfer als Maskottchen).
Jeden Morgen erscheint ein 45–60-Sekunden-Short auf Deutsch und Englisch für IT- und Security-Leute.

Aufgabe: Wähle aus den KANDIDATEN die {n} besten Themen für das heutige Video aus und ordne sie nach Eignung.
Kriterien: echte Relevanz (aktiv ausgenutzt, viele Betroffene, verbreitete Produkte), Neuigkeitswert,
konkreter Handlungsbedarf, Story-Potenzial für einen starken Hook. Mindestens ein Thema soll – wenn vorhanden –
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

Antworte als JSON:
{{"topics": [{{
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
        "news": [{"source": i["source"], "title": i["title"], "summary": i["summary"][:350],
                  "url": i["url"], "published": i["published"]} for i in c["items"][:5]],
    }


def render_mail(day: str, token: str, topics: list[dict], stats: dict) -> tuple[str, str]:
    rows, text = [], [f"KEV Themen für {day}", "", "Antworte mit der Nummer (z. B. 2), optional mit Hinweis.", ""]
    for t in topics:
        col, label = AMPEL.get(t.get("ampel", "gelb"), AMPEL["gelb"])
        src = " · ".join(f'<a href="{html.escape(u)}" style="color:#1565c0">Quelle {i+1}</a>'
                         for i, u in enumerate(t.get("sources", [])[:4]))
        tags = []
        if t.get("ot"):
            tags.append("OT")
        if t.get("kind") == "basics":
            tags.append("Grundlagen")
        tags += t.get("cves", [])[:3]
        tag_html = " ".join(f'<span style="background:#eef2f6;border-radius:4px;padding:1px 6px;font-size:12px">{html.escape(x)}</span>' for x in tags)
        rows.append(f"""
<tr><td style="padding:14px 0;border-bottom:1px solid #e3e8ee">
  <div style="font-size:13px;color:#667">THEMA {t['rank']} · Vertrauen: {html.escape(t.get('confidence',''))}</div>
  <div style="font-size:18px;font-weight:bold;margin:4px 0">{html.escape(t.get('title_de',''))}</div>
  <div style="font-size:13px;color:#667;margin-bottom:6px">EN: {html.escape(t.get('title_en',''))}</div>
  <div><span style="background:{col};color:#fff;border-radius:4px;padding:2px 8px;font-size:12px;font-weight:bold">{label}</span> {tag_html}</div>
  <div style="margin:8px 0;padding:8px 10px;background:#0d1b2a;color:#39ff88;border-radius:6px;font-family:monospace">Hook: {html.escape(t.get('hook_de',''))}</div>
  <div style="margin:6px 0">{html.escape(t.get('summary_de',''))}</div>
  <div style="margin:6px 0"><b>Tipp:</b> {html.escape(t.get('action_de',''))}</div>
  <div style="font-size:13px;color:#667">Warum heute: {html.escape(t.get('why',''))}</div>
  <div style="font-size:13px;margin-top:4px">{src}</div>
</td></tr>""")
        text += [f"{t['rank']}. {t.get('title_de','')} [{t.get('ampel','')}]",
                 f"   Hook: {t.get('hook_de','')}", f"   {t.get('summary_de','')}",
                 "   " + " ".join(t.get("sources", [])[:3]), ""]
    warn = ""
    if stats.get("errors"):
        warn = ('<div style="font-size:12px;color:#a66;margin-top:12px">Nicht erreichbar: '
                + html.escape("; ".join(stats["errors"])) + "</div>")
    body = f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;color:#1b2a3a">
<div style="background:#0d1b2a;color:#e8eef4;padding:14px 16px;border-radius:8px">
  <div style="font-size:20px;font-weight:bold">KEV · Themen für {day}</div>
  <div style="font-size:13px;color:#9fb3c8">{stats['kev']} neue KEV-Einträge · {stats['items']} Meldungen · {stats['cands']} Kandidaten geprüft</div>
</div>
<p style="font-size:15px"><b>Antworte einfach auf diese Mail</b> mit der Nummer des Themas, z.&nbsp;B. <code>2</code>.<br>
Optional mit Hinweis: <code>2 – Fokus auf Fortinet-Kunden</code>. Mit <code>nix</code> fällt das Video heute aus.</p>
<table style="width:100%;border-collapse:collapse">{''.join(rows)}</table>
{warn}
<div style="font-size:11px;color:#99a;margin-top:16px">{token} · Modell: {html.escape(stats.get('model',''))}</div>
</div>"""
    return body, "\n".join(text)


def write_state(day: str, name: str, data) -> None:
    d = STATE / day
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    now = datetime.now(timezone.utc)
    local = now.astimezone(BERLIN)
    if os.environ.get("FORCE") != "1" and local.hour != 5:
        print(f"Nicht 5 Uhr in Berlin ({local:%H:%M}) – übersprungen.")
        return 0
    day = local.strftime("%Y-%m-%d")
    token = f"[KEV-{day}]"
    status = {"stage": "research", "day": day, "started": now.isoformat(), "ok": False}
    try:
        since = now - timedelta(hours=30)
        kev, kev_err = sources.fetch_kev(since)
        items, errors = sources.fetch_feeds(since)
        if kev_err:
            errors.append(kev_err)
        cands = sources.build_candidates(kev, items)
        for c in cands:
            sources.score(c, {}, {})
        cands.sort(key=lambda c: c["score"], reverse=True)
        cve_list = [cv for c in cands[:40] for cv in c["cves"]]
        epss = sources.fetch_epss(cve_list)
        top_cves = [cv for c in cands[:15] for cv in c["cves"]][:12]
        cvss = sources.fetch_cvss(top_cves)
        for c in cands:
            sources.score(c, epss, cvss)
        cands.sort(key=lambda c: c["score"], reverse=True)
        top = [compact(c, epss, cvss) for c in cands[:18]]
        write_state(day, "candidates.json", top)

        n = 4
        result, model = llm.generate_json(PROMPT.format(n=n, cands=json.dumps(top, ensure_ascii=False)))
        topics = result.get("topics", [])[:5]
        allowed = {i["url"] for c in top for i in c["news"]} | {c["kev"]["url"] for c in top if c.get("kev")}
        for i, t in enumerate(topics, 1):
            t["rank"] = i
            t["sources"] = [u for u in t.get("sources", []) if u in allowed]  # keine erfundenen Links
        write_state(day, "topics.json", {"token": token, "model": model, "topics": topics})

        stats = {"kev": len(kev), "items": len(items), "cands": len(cands), "errors": errors, "model": model}
        html_body, text_body = render_mail(local.strftime("%d.%m.%Y"), token, topics, stats)
        mailer.send_html(f"{token} Themen für heute – bitte wählen", html_body, text_body)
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
        (STATE / "status" / "research.json").write_text(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
