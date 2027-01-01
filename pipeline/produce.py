"""Etappe 2: aus dem gewählten Thema entsteht das Video (DE + EN) und geht zur Freigabe per Mail.

Aufruf: python -m pipeline.produce
- erste Fassung, wenn state/<Tag>/choice.json existiert und noch keine Produktion läuft
- neue Fassung, wenn state/<Tag>/feedback_pending.json existiert (Änderungswunsch per Mail)
"""
from __future__ import annotations

import html
import re
import json
import os
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from . import progress, scorecard, llm, mailer, render, script_agent, tts

BERLIN = ZoneInfo("Europe/Berlin")
ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
OUT = ROOT / "out"
STATUS_COL = {"grundwissen": "#4a90c2", "belegt": "#2e9e5b", "teilweise": "#f5a623", "unbelegt": "#e53935", "falsch": "#e53935"}


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)
    progress.from_log(" ".join(map(str, a)))


def _domains(urls: list[str]) -> str:
    names = []
    for u in urls:
        h = urlparse(u).netloc.replace("www.", "")
        h = {"nvd.nist.gov": "NVD", "cisa.gov": "CISA", "heise.de": "heise", "wid.cert-bund.de": "BSI",
             "bleepingcomputer.com": "BleepingComputer", "thehackernews.com": "The Hacker News",
             "securityweek.com": "SecurityWeek", "therecord.media": "The Record"}.get(h, h)
        if h and h not in names:
            names.append(h)
    return " · ".join(names[:3])


def release(tag: str, title: str, files: list[Path], notes: str) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo or not os.environ.get("GH_TOKEN"):
        return ""
    r = subprocess.run(["gh", "release", "create", tag, *map(str, files), "--title", title, "--notes", notes,
                        "--repo", repo], capture_output=True, text=True)
    if r.returncode != 0:
        if "already exists" not in (r.stderr or ""):
            raise subprocess.CalledProcessError(r.returncode, "gh release create", r.stdout, r.stderr)
        # Release aus einem abgebrochenen Lauf: Dateien ersetzen statt scheitern
        subprocess.run(["gh", "release", "upload", tag, *map(str, files), "--clobber", "--repo", repo], check=True)
    return f"https://github.com/{repo}/releases/tag/{tag}"


VIS_LABEL = {"terminal": "Terminal", "versions": "Versionen", "mitigations": "Maßnahmen", "flow": "Ablauf",
             "compare": "Vergleich", "list": "Liste",
             "doors": "Gebäude-Grafik"}


def _improve(res: dict, explain: bool, qa: dict | None = None) -> list[str]:
    """Nummerierte Nachbesserungen wie in der Telegram-Bewertung (für Antworten wie „Punkt 2 umsetzen“)."""
    rv = scorecard._review(res)
    return ((rv.get("improve") or []) + [f"{n}: {v}" for n, v, ok in scorecard.metrics(res.get("de") or {}, explain, qa)
                                          if not ok])[:5]


MAX_HOLDS = 2  # danach doch zeigen (mit Hinweis), damit nichts endlos hängt


def _hold(kind: str, day: str, version: int, res: dict, explain: bool, qa: dict | None, stage: str, prod: dict) -> bool:
    """Qualitäts-Tor (Wunsch 26.12.): Tobias bekommt nur Fassungen OHNE offene Nachbessern-Punkte.
    Offene gemessene Mängel → nicht senden, sondern an die Claude-Redaktion (Fallback: automatische Überarbeitung)."""
    if os.environ.get("GATE", "1") != "1":
        return False
    # Hook-Regel wirkt in den Skript-Runden und beim Storyboard; ein fertiges Video wird dafür nicht neu produziert
    bad = [f"{n}: {v}" for n, v, ok in scorecard.metrics(res.get("de") or {}, explain, qa)
           if not ok and not (stage == "Video" and n == "Hook")]
    if not bad:
        return False
    held = sum(1 for v in prod.get("versions", []) if v.get("held"))
    if held >= MAX_HOLDS:
        return False
    from . import redaktion, telegram
    text = f"Automatische Abnahme ({stage}) nicht bestanden – selbst beheben: " + "; ".join(bad)
    redaktion.enqueue(day, kind, version, text, ["text", "layout"],
                      {"text": "Nachbessern: " + "; ".join(bad), "received": datetime.now(timezone.utc).isoformat(),
                       "reuse_script": False, "auto_approve": False, "from_storyboard": False})
    name = "Erklärvideo" if explain else "Bug des Tages"
    if telegram.enabled():
        telegram.send(f"⏳ {name}: v{version} besteht die Qualitätsprüfung noch nicht – die Agenten bessern selbst nach. "
                      "Du bekommst nur die fertige Fassung (meist in 60–90 Min.).")
    print(f"Qualitäts-Tor: {name} v{version} zurückgehalten – {'; '.join(bad)[:300]}")
    return True


def _agents_html(res: dict, rev: dict, fc_ok) -> str:
    """Wer hat was gemacht – Status jedes Agenten mit Ampel."""
    def row(ok, name, txt):
        col = {True: "#2e9e5b", False: "#e53935", None: "#f0a500"}[ok]
        sym = {True: "✓", False: "!", None: "~"}[ok]
        return (f'<tr><td style="padding:3px 6px;vertical-align:top"><span style="color:#fff;background:{col};'
                f'border-radius:10px;padding:0 7px;font-size:12px">{sym}</span></td><td style="padding:3px 6px;'
                f'font-size:13px;vertical-align:top"><b>{name}</b><br><span style="color:#556">{txt}</span></td></tr>')
    rows = []
    vr = (res.get("viral") or [])
    if vr:
        first, last = vr[0], vr[-1]
        sc = last.get("viral_score", 0)
        hooks = "; ".join(html.escape(h) for h in (last.get("hook_variants") or [])[:3])
        rows.append(row(sc >= 75 if sc else None, "Viralitäts-Experte",
                        f"{first.get('viral_score')} → {sc}/100 in {len(vr)} Runde(n)"
                        + (f"<br>Alternative Hooks: {hooks}" if hooks else "")
                        + (f"<br>Absprung-Risiko: {html.escape('; '.join(last.get('retention_risks') or [])[:300])}"
                           if last.get("retention_risks") else "")))
    rows.append(row((rev.get("score") or 0) >= 7 if rev else None, "Redakteur (Skript-Kritik)",
                    f"{rev.get('score', '–')}/10, Hook {rev.get('hook_score', '–')}/10"))
    rows.append(row(bool(fc_ok), "Faktenprüfer", "alles belegt" if fc_ok else "Hinweise – siehe Faktencheck unten"))
    bf = res.get("brand") or []
    if res.get("art") is not None:
        rows.append(row(bool(res.get("art")), "Szenenbild-Agent",
                        html.escape("; ".join(res["art"])) if res.get("art") else "keine passende Analogie gefunden"))
    rows.append(row(True, "Marken-Wächter", ("Korrigiert: " + html.escape("; ".join(bf))[:500]) if bf else "alles markenkonform"))
    for lang, q in (res.get("qa") or {}).items():
        a, v = q.get("audio", {}), q.get("vision", {})
        bits = [f"Sync max. {a.get('sync_max_s')} s", f"Lautheit {a.get('lufs')} LUFS", f"{a.get('duration')} s"]
        if a.get("fixed"):
            bits.append("Ton selbst repariert: " + "; ".join(a["fixed"]))
        bits += a.get("critical", []) + a.get("warnings", [])
        iss = [f"Bild {i.get('frame')}: {i.get('issue')}" + (" (kritisch)" if i.get("severity") == "critical" else "")
               for i in v.get("issues", [])]
        if v.get("error"):
            iss.append("Bildprüfung nicht möglich: " + v["error"][:80])
        rows.append(row(q.get("ok") if v.get("ok") is not None else (None if not a.get("critical") else False),
                        f"Video-Prüfer {lang.upper()}", html.escape(" · ".join(bits))
                        + ("<br>" + html.escape("; ".join(iss))[:600] if iss else "<br>Standbilder ohne Befund")))
    return f'<table style="width:100%;border-collapse:collapse">{"".join(rows)}</table>'


def _panel_text(sc: dict) -> str:
    v = sc.get("visual")
    if v == "flow" and sc.get("steps"):
        return "<br><span style='font-size:12px;color:#0b6e99'>" + " → ".join(html.escape(x) for x in sc["steps"]) + "</span>"
    if v == "compare" and sc.get("columns"):
        return "<br><span style='font-size:12px;color:#0b6e99'>" + " | ".join(
            html.escape(f"{c['title']}: {c.get('subtitle', '')} – {', '.join(c.get('points', []))}") for c in sc["columns"]) + "</span>"
    if v == "doors" and sc.get("doors"):
        d = sc["doors"]
        return ("<br><span style='font-size:12px;color:#0b6e99'>" + html.escape(
            f"{d.get('mode')}: {d.get('main')} ({d.get('check')}) | {d.get('back')} | drinnen: {d.get('inside')}") + "</span>")
    if v == "list" and sc.get("items"):
        return ("<br><span style='font-size:12px;color:#0b6e99'>" + html.escape(sc.get("list_title", "")) + ": "
                + "; ".join(html.escape(x) for x in sc["items"]) + "</span>")
    return ""


def render_mail(day_h: str, token: str, version: int, topic: dict, res: dict, rel_url: str,
                feedback: str, explain: bool = False) -> tuple[str, str]:
    de, en = res["de"], res["en"]
    rows = "".join(
        f'<tr style="border-top:1px solid #e3e8ee"><td style="padding:6px 4px;vertical-align:top;color:#5f7891">{i}</td>'
        f'<td style="padding:6px 4px;vertical-align:top"><span style="background:#0d1b2a;color:#39ff88;border-radius:4px;'
        f'padding:1px 6px;font-size:12px;font-family:monospace">{html.escape(sc["keyword"])}</span><br>'
        f'{"<span style=\'font-size:11px;color:#667\'> · " + VIS_LABEL.get(sc["visual"], sc["visual"]) + "</span>" if sc.get("visual", "mascot") != "mascot" else ""}<br>'
        f'{html.escape(sc["text"])}'
        f'{"<br><code style=\'font-size:12px;color:#2e7d32\'>" + "<br>".join(html.escape(l) for l in sc.get("lines", [])) + "</code>" if sc.get("lines") else ""}'
        f'{_panel_text(sc)}'
        f'</td></tr>'
        for i, sc in enumerate(de["scenes"], 1))
    lists = (f'<table style="width:100%;font-size:14px"><tr><td style="vertical-align:top;width:50%"><b style="color:#e53935">Betroffen</b><br>'
             + "<br>".join("✗ " + html.escape(x) for x in de.get("affected", []))
             + ("<br><b style=\'color:#2e9e5b\'>Update auf</b><br>" + "<br>".join("✓ " + html.escape(x) for x in de.get("fixed", []))
                if de.get("fixed") else "") +
             '</td><td style="vertical-align:top"><b style="color:#2e9e5b">Gegenmaßnahmen</b><br>'
             + "<br>".join("✓ " + html.escape(x) for x in de.get("mitigations", [])) + "</td></tr></table>")
    claims = "".join(
        f'<tr style="border-top:1px solid #e3e8ee"><td style="padding:4px"><span style="color:#fff;background:'
        f'{STATUS_COL.get(c.get("status"), "#999")};border-radius:4px;padding:1px 6px;font-size:11px">'
        f'{html.escape(c.get("status", ""))}</span></td><td style="padding:4px;font-size:13px">{html.escape(c.get("claim", ""))}'
        f'{" <i style=color:#667>– " + html.escape(c.get("note", "")) + "</i>" if c.get("note") and c.get("status") != "belegt" else ""}'
        f'</td><td style="padding:4px;font-size:12px;color:#667">{html.escape(str(c.get("source", "")))}</td></tr>'
        for c in res["factcheck"].get("claims", []))
    fc_ok = res["factcheck"].get("all_ok")
    rev = res["reviews"][-1] if res["reviews"] else {}
    srcs = "<br>".join(f'Q{s.get("n", i + 1)}: <a href="{html.escape(s["url"])}" style="color:#1565c0">{html.escape(s["url"][:70])}</a>'
                       f'{"" if s.get("fulltext", True) else " (nur Kurztext)"}' for i, s in enumerate(res["sources"]))
    fb_html = (f'<div style="background:#fff8e1;padding:8px 10px;border-radius:6px;margin:10px 0">'
               f'Umgesetztes Feedback: <i>{html.escape(feedback)}</i></div>' if feedback else "")
    h2 = lambda t: (f'<div style="font-size:13px;letter-spacing:1px;color:#5f7891;font-weight:bold;margin:20px 0 8px;'  # noqa: E731
                    f'border-bottom:2px solid #39ff88;padding-bottom:4px">{t}</div>')
    words = script_agent.word_count(de)
    agents_html = scorecard.html_block(res, explain, res.get("qa")) + _agents_html(res, rev, fc_ok)
    body = f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;color:#1b2a3a">
<div style="background:#0d1b2a;color:#e8eef4;padding:14px 16px;border-radius:8px">
  <div style="font-size:12px;letter-spacing:2px;color:#39ff88;font-weight:bold">BITEY · {"ERKLÄRVIDEO" if explain else "VIDEO"} ZUR FREIGABE · VERSION {version}</div>
  <div style="font-size:19px;font-weight:bold;color:#e8eef4;margin-top:4px">{html.escape(de.get('title', ''))}</div>
  <div style="font-size:13px;color:#9fb3c8">{day_h} · DE {words} Wörter · EN: {html.escape(en.get('title', ''))}</div>
</div>
{fb_html}
<p style="font-size:15px"><b>Die Vorschauen hängen an (DE und EN).</b> Antworte auf diese Mail mit<br>
<code>ok</code> → freigeben &nbsp;·&nbsp; oder einfach deinen <b>Änderungswunsch</b>, z.&nbsp;B.
<code>Hook schärfer, Fortinet-Versionen nennen</code> → neue Version kommt per Mail.</p>
{h2("AGENTEN-KETTE")}{agents_html}
{h2("SKRIPT (DE)")}<table style="width:100%;border-collapse:collapse;font-size:14px">{rows}</table>
{"" if explain else h2("EINBLENDUNGEN") + lists}
{h2("FAKTENCHECK – " + ("ALLES BELEGT" if fc_ok else "BITTE PRÜFEN"))}
<table style="width:100%;border-collapse:collapse">{claims}</table>
<div style="font-size:12px;color:#667;margin-top:6px">{"Erste Fassung enthielt unbelegte Aussagen – automatisch korrigiert." if res["factcheck"].get("corrected") else ""}</div>
{h2("REDAKTIONS-CHECK")}
<div style="font-size:14px">Gesamt {rev.get('score', '–')}/10 · Hook {rev.get('hook_score', '–')}/10<br>
<span style="font-size:13px;color:#667">{html.escape("; ".join(rev.get("issues") or [])[:400])}</span></div>
{h2("FÜR YOUTUBE")}
<div style="font-size:14px"><b>DE:</b> {html.escape(de.get('title', ''))}<br>{html.escape(de.get('description', ''))}<br>
<span style="color:#1565c0">{html.escape(" ".join(de.get('hashtags', [])[:6]))}</span><br><br>
<b>EN:</b> {html.escape(en.get('title', ''))}<br>{html.escape(en.get('description', ''))}</div>
{h2("QUELLEN")}<div style="font-size:13px">{srcs}</div>
<div style="font-size:13px;margin-top:14px">Volle Auflösung (1080×1920): {f'<a href="{rel_url}" style="color:#1565c0">GitHub-Release</a>' if rel_url else "im Ordner out/ des Laufs"}</div>
<div style="font-size:11px;color:#99a;margin-top:16px">{token} · Stimme: {html.escape(' | '.join(res.get('voices', {}).values()) or 'KI-Sprachausgabe')} · Video KI-generiert (bei Upload kennzeichnen)</div>
</div>"""
    text = "\n".join([f"Bitey Video v{version}: {de.get('title','')}", "Antworte mit ok oder Änderungswunsch.", ""]
                     + [f"{i}. [{sc['keyword']}] {sc['text']}" for i, sc in enumerate(de["scenes"], 1)])
    return body, text


def _prepare_audio(res: dict, lang: str, work: Path, prev_audio: Path, max_speech: float) -> dict:
    sc = res[lang]
    tj, tw = prev_audio / f"timing_{lang}.json", prev_audio / f"voice_{lang}.wav"
    if tj.exists() and tw.exists():
        meta = json.loads(tj.read_text())
        meta["audio"] = str(tw)
        from . import lesezeit
        meta = lesezeit.undo(meta, work / f"reuse_{lang}", log=log)  # Pausen werden gleich neu (richtig) gesetzt
        if meta.get("heard"):  # Wortanfänge auf Stimmeinsatz, Artefakte am Ende entfernen
            meta["heard"] = tts.snap_words(meta["heard"], tw)
            meta["duration"] = tts.cut_after_last_word(tw, meta["heard"][-1]["end"])
            meta["heard"] = [h for h in meta["heard"] if h["start"] < meta["duration"]]
        if meta.get("heard"):  # mit aktuellem Abgleich neu berechnen
            toks, owner = [], []
            for i, s_ in enumerate(sc["scenes"]):
                for tok in s_["text"].split():
                    toks.append(tok)
                    owner.append(i)
            meta["words"] = tts.align(toks, meta["heard"], meta["duration"])
            for i, s_ in enumerate(meta["scenes"]):
                ws = [w for w, o in zip(meta["words"], owner) if o == i]
                if ws:
                    s_["start"], s_["end"] = ws[0]["start"], ws[-1]["end"]
            for i in range(len(meta["scenes"]) - 1):
                meta["scenes"][i]["end"] = max(meta["scenes"][i]["end"], meta["scenes"][i + 1]["start"] - 0.05)
        meta["scenes"] = [{**m, **{k: v for k, v in s_.items() if k not in ("start", "end")}}
                          for m, s_ in zip(meta["scenes"], sc["scenes"])]
        log(f"Stimme {lang}: aus Vorversion übernommen")
        return meta
    log(f"Stimme {lang} …")
    return tts.synthesize(sc["scenes"], lang, work / f"tts_{lang}", max_speech=max_speech)


def run_job(job: dict, day: str, local: datetime) -> dict:
    from .jobs import files as jfiles, token as jtoken
    kind = job["kind"]
    explain = kind == "explain"
    d = STATE / day
    fl = jfiles(d, kind)
    topics = json.loads((d / "topics.json").read_text())
    cands = json.loads((d / "candidates.json").read_text()) if (d / "candidates.json").exists() else []
    if explain:
        letter = job["choice"]["explainer"]
        topic = next(o for o in topics.get("explainers", []) if o.get("letter") == letter)
        from . import explainers as _ex
        fresh = next((b for b in _ex.BACKLOG if b["id"] == topic.get("id")), None)
        if fresh:  # aktuelle Backlog-Felder (Quellen, Suchbegriffe) gewinnen
            topic = {**topic, **fresh}
        topic["_day"] = day
    else:
        rank = job["choice"]["ranks"][0]
        topic = next(t for t in topics["topics"] if t["rank"] == rank)
    prod = job["prod"]
    version = len(prod["versions"]) + 1
    if not prod["versions"]:  # Archiv-Agent: neues Thema nie doppelt produzieren
        from . import archiv
        dup = archiv.duplicate_of(kind, topic, day)
        if dup:
            from . import telegram
            prod["status"] = "duplicate"
            fl["prod"].write_text(json.dumps(prod, ensure_ascii=False, indent=2))
            if fl["fb"].exists():
                fl["fb"].unlink()
            yt = " (auf YouTube online)" if dup.get("youtube_de") or dup.get("youtube_en") else ""
            telegram.send(f"🛑 <b>Doppeltes Thema verhindert</b>\n„{html.escape(topic.get('title_de', ''))}“ wurde schon am "
                          f"{dup['day'][8:10]}.{dup['day'][5:7]}. als „{html.escape(dup.get('title_de', ''))}“ veröffentlicht{yt}.\n"
                          "Antworte mit einer anderen Themennummer bzw. einem anderen Buchstaben.")
            log(f"Duplikat verhindert: {topic.get('title_de')} = {dup['key']}")
            return {"kind": kind, "version": 0, "duplicate": dup["key"]}
    previous = None
    if job["feedback"] and prod["versions"]:
        imp = prod["versions"][-1].get("improve") or []
        def _expand(m):
            i = int(m.group(1)) - 1
            return f"„{imp[i]}“" if 0 <= i < len(imp) else m.group(0)
        job["feedback"] = re.sub(r"(?i)\bpunkt\s*(\d)\b", _expand, job["feedback"])
        previous = json.loads(fl["script"](version - 1).read_text())["de"]
    log(f"Produziere {kind} {day} v{version}: {topic['title_de']}")
    pv0 = prod["versions"]
    sb_stage = (os.environ.get("STORYBOARD", "1") == "1" and not job.get("reuse_script") and not job.get("auto_approve")
                and (not pv0 or pv0[-1].get("storyboard")))
    progress.start(day, kind, version, "storyboard" if sb_stage else "video")
    if job.get("redaktion_note"):  # Zwischenstand der Claude-Redaktion: was geändert wurde, und dass es jetzt läuft
        try:
            from . import telegram
            if telegram.enabled():
                nm = "Erklärvideo" if kind == "explain" else "Bug des Tages"
                telegram.send(f"🧑‍💻 <b>Claude-Redaktion · {html.escape(nm)}</b>\n"
                              f"{html.escape(job['redaktion_note'][:1500])}\n\n"
                              f"▶️ v{version} wird jetzt produziert (ca. 10–20 Min.). Antworten hierauf gehen als "
                              "Nachtrag an Claude.", ref={"kind": kind, "day": day})
        except Exception as e:  # noqa: BLE001
            log("Telegram (Redaktions-Zwischenstand):", e)
    if not sb_stage:
        progress.step("Skript übernehmen/überarbeiten", force=True)
    new_voice = False
    if job.get("reuse_script") and prod["versions"]:
        pre = fl["script"](version)
        if pre.exists() and json.loads(pre.read_text()).get("en"):
            # Claude-Redaktion hat das korrigierte Skript schon als neue Version abgelegt -> dieses verwenden
            # (früher wurde hier stur die Vorversion geladen und die Korrektur ging verloren); Text neu -> neue Stimme
            log("Skript der Claude-Redaktion wird übernommen (neu vertonen)")
            res = json.loads(pre.read_text())
            res.pop("qa", None)
            new_voice = True
        else:
            log("Nur neu vertonen/rendern – Skript bleibt unverändert")
            res = json.loads(fl["script"](version - 1).read_text())
        # aktuelle Markenregeln (z. B. Schleifen-Ende) auch auf übernommene Skripte anwenden;
        # ändert sich dabei gesprochener Text, wird die Stimme neu erzeugt statt wiederverwendet
        from . import brand
        for lang_ in ("de", "en"):
            if res.get(lang_):
                before = [x.get("text") for x in res[lang_].get("scenes", [])]
                had_cta = any(x.get("visual") == "cta" for x in res[lang_].get("scenes", []))
                fx = brand.enforce(res[lang_], kind, lang_)
                from . import bildtext
                fx += bildtext.sync_panels(res[lang_])  # Maßnahmen-Grafik = gesprochene Punkte
                if had_cta:
                    brand.add_cta(res[lang_], kind, lang_, res[lang_].get("cta_question", ""))
                if [x.get("text") for x in res[lang_].get("scenes", [])] != before:
                    new_voice = True
                    log(f"Markenregeln {lang_}: " + "; ".join(fx))
    elif fl["script"](version).exists() and json.loads(fl["script"](version).read_text()).get("en"):
        # Lauf wurde abgebrochen (z. B. Zeitlimit) -> fertiges Skript weiterverwenden, spart KI-Aufrufe
        log("Fertiges Skript aus abgebrochenem Lauf wird weiterverwendet")
        res = json.loads(fl["script"](version).read_text())
        res.pop("qa", None)
    elif explain:
        res = script_agent.produce_explainer(topic, cands, feedback=job["feedback"], previous=previous, log=log)
    else:
        res = script_agent.produce_scripts(topic, cands, note=job["choice"].get("note", ""),
                                           feedback=job["feedback"], previous=previous, log=log)
    fl["script"](version).write_text(json.dumps(res, ensure_ascii=False, indent=2))
    if os.environ.get("SCRIPT_ONLY") == "1":  # Testlauf: nur Skript + Faktencheck, keine Stimme/Video/Mail
        log("SCRIPT_ONLY: Skript gespeichert, Rest übersprungen")
        return {"kind": kind, "ok": True, "version": version, "title": res["de"].get("title"), "script_only": True,
                "factcheck_ok": res["factcheck"].get("all_ok"), "score": (res["reviews"] or [{}])[-1].get("score")}
    if explain and version == 1:
        from . import explainers
        explainers.mark_used(topic.get("id", ""))
    pv = job["prod"]["versions"]
    if sb_stage:  # Storyboard am Anfang und solange daran gefeilt wird
        return _storyboard_stage(job, kind, day, version, topic, res, local, fl)

    tag_base = job["prod"].get("tag_base") or (f"erkl-{day}" if explain else f"video-{day}")
    work = OUT / day / kind / f"v{version}"
    work.mkdir(parents=True, exist_ok=True)
    date_h = local.strftime("%d.%m.%Y")
    src_line = _domains([s["url"] for s in res["sources"]])
    prev_audio = work / "prev_audio"
    if job.get("reuse_script") and prod["versions"] and not new_voice:
        try:  # Stimme der Vorversion wiederverwenden (gleicher Klang, schont das Gemini-Kontingent)
            subprocess.run(["gh", "release", "download", os.environ.get("REUSE_TAG") or f"{tag_base}-v{version-1}", "-p", "voice_*", "-p",
                            "timing_*", "-D", str(prev_audio), "--repo", os.environ.get("GITHUB_REPOSITORY", "")],
                           check=True, capture_output=True)
        except Exception as e:  # noqa: BLE001
            log("Keine Stimme der Vorversion verfügbar:", getattr(e, "stderr", e))
    from .brand import CTA_SECONDS
    from .brand import LENGTH
    max_speech = LENGTH["explain" if explain else "threat"][1] + 6.0 + CTA_SECONDS  # Ziel + Puffer + fester Abschluss-Aufruf
    progress.step("Stimme DE & EN", force=True)
    metas, voices = {}, {}
    for lang in ("de", "en"):
        meta = _prepare_audio(res, lang, work, prev_audio, max_speech)
        voices[lang] = f'{meta.get("engine")} / {meta.get("voice")}' + (
            f' (Abgleich {meta["align_ratio"]:.0%})' if meta.get("align_ratio") is not None else "")
        if meta.get("fallback_reason"):
            voices[lang] += f' [Ersatz, weil: {meta["fallback_reason"][:120]}]'
        log("Stimme:", voices[lang])
        from . import lesezeit
        meta = lesezeit.apply(meta, log=lambda m, _l=lang: log(f"{m} [{_l}]"), script=res.get(lang) if isinstance(res, dict) else None)  # Grafiken lange genug stehen lassen
        metas[lang] = meta
    # beide Sprachen parallel rendern (spart Laufzeit = GitHub-Minuten)
    from concurrent.futures import ProcessPoolExecutor
    stem = f"Bitey{'_erklaert' if explain else ''}_{day}_v{version}"
    progress.step("Rendern DE & EN", "beide Sprachen parallel, dauert ca. 5–10 Min.", force=True)
    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = {lang: ex.submit(render.render, metas[lang], res[lang], lang, date_h, src_line,
                                work / f"{stem}_{lang}.mp4") for lang in ("de", "en")}
        full = {lang: f.result() for lang, f in futs.items()}
    from . import qa
    progress.step("Video-Prüfung", force=True)
    res["qa"] = {}
    for lang in ("de", "en"):
        try:
            res["qa"][lang] = qa.check(full[lang], metas[lang], res[lang], kind, lang, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"Video-Prüfer {lang} fehlgeschlagen: {llm.redact(str(e))[:150]}")
        # Rausch-Wächter (Pflicht, ganz am Ende): kein Rauschen nach dem letzten Wort – schneiden und nachprüfen
        from . import endnoise
        ec = (endnoise.end_class(kind, lang, res[lang]["scenes"][-1].get("text", ""))
              if res[lang]["scenes"][-1].get("visual") == "cta" else None)
        nb = endnoise.voice_end(full[lang]) or 0.0  # gemessenes Sprechende (Zeitplan schließt Geräusche oft ein)

        def _clean_now() -> bool:
            c = endnoise.find_cut(endnoise._pcm(full[lang]), ec)
            return c is None or (nb and c < nb + 0.1 and endnoise.find_cut(endnoise._pcm(full[lang])[int((nb + 0.1) * endnoise.SR):], ec) is None)
        try:
            from .qa import loudness_gain
            loudness_gain(full[lang], log=lambda m, _l=lang: log(f"{m} [{_l}]"))
        except Exception as e:  # noqa: BLE001
            log(f"Lautheit {lang}: nicht angepasst ({e})")
        if nb:  # IMMER: alles nach dem gemessenen Sprechende entfernen (Hauch, Zischen, Rauschen, „t“-Nachklang)
            nb = endnoise.soften_tail(full[lang], nb)
            log(f"Rausch-Wächter {lang}: nach dem Sprechende ({nb:.2f} s) alles stumm, weich ausgeblendet")
        for attempt in range(2):
            r = endnoise.clean(full[lang], video=True, end_class=ec, not_before=nb)
            if r["cut_at"] is not None:
                log(f"Rausch-Wächter {lang}: Rauschen am Ende ab {r['cut_at']} s entfernt ({r['removed_db']} dB)")
            if r["ok"] and _clean_now():
                break
        else:
            log(f"Rausch-Wächter {lang}: Ende nach 2 Versuchen nicht sauber")
        rep = endnoise.end_report(full[lang])  # Abnahme: kein Abreißen, kein abgesetztes Einzelwort
        if rep["abrupt"]:
            endnoise.soften_tail(full[lang], max(nb, rep["end"] - 0.05))
            rep = endnoise.end_report(full[lang])
            log(f"Abnahme {lang}: Ende riss ab – weich nachgeblendet")
        if rep["isolated"]:
            log(f"Abnahme {lang}: letztes Wort steht einzeln nach einer Pause (klingt abgehackt)")
        res["qa"].setdefault(lang, {}).setdefault("audio", {})["end_clean"] = bool(_clean_now()) and not rep["abrupt"]
        res["qa"][lang]["audio"]["end_isolated"] = rep["isolated"]
        try:  # Endwert messen, nicht den Wert vor dem Nachregeln berichten
            fl_ = qa.final_lufs(full[lang])
            if fl_ is not None:
                au = res["qa"][lang]["audio"]
                au["lufs_before"], au["lufs"] = au.get("lufs"), fl_
                au["critical"] = [x for x in au.get("critical", []) if not x.startswith("Lautheit")]
                if not (-15.2 <= fl_ <= -12.5):
                    au["critical"].append(f"Lautheit {fl_} LUFS (Ziel -14)")
                vv = res["qa"][lang].get("vision") or {}
                res["qa"][lang]["ok"] = not au["critical"] and vv.get("ok") is not False
        except Exception as e:  # noqa: BLE001
            log(f"Lautheit {lang}: Endmessung fehlgeschlagen ({e})")
    fl["script"](version).write_text(json.dumps(res, ensure_ascii=False, indent=2))  # inkl. Prüfer-Ergebnis
    files, previews, audio_files = [], [], []
    import shutil
    for lang in ("de", "en"):
        files.append(full[lang])
        keep_w, keep_t = work / f"voice_{lang}.wav", work / f"timing_{lang}.json"
        if Path(metas[lang]["audio"]).resolve() != keep_w.resolve():
            shutil.copy(metas[lang]["audio"], keep_w)
        keep_t.write_text(json.dumps({**metas[lang], "audio": keep_w.name}, ensure_ascii=False))
        audio_files += [keep_w, keep_t]
        previews.append(render.preview(full[lang], work / f"Vorschau_{'Erklaer_' if explain else ''}{lang}_v{version}.mp4"))
    (work / "script.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))

    rel_url = ""
    try:
        if os.environ.get("NO_RELEASE") == "1":
            raise RuntimeError("Testlauf ohne Release")
        progress.step("Hochladen", force=True)
        rel_url = release(f"{tag_base}-v{version}",
                          f"Bitey {'erklärt ' if explain else ''}{date_h} v{version}: {res['de'].get('title','')}",
                          files + [work / "script.json"] + audio_files, res["de"].get("description", ""))
    except Exception as e:  # noqa: BLE001
        log("Release fehlgeschlagen:", e)

    token = jtoken(kind, day)
    res["voices"] = voices
    body, text = render_mail(date_h, token, version, topic, res, rel_url, job["feedback"], explain=explain)
    what = "Erklärvideo" if explain else ""
    warn = "⚠ Prüfer-Hinweis · " if any(q.get("ok") is False for q in res["qa"].values()) else ""
    subject = f"{token} {warn}{what + ' ' if what else ''}v{version} zur Freigabe: {res['de'].get('title','')}"
    progress.step("An Telegram senden", force=True)
    auto = bool(job.get("auto_approve"))  # „Änderung … Freigegeben“: nach der Änderung direkt übergeben
    held = not auto and _hold(kind, day, version, res, explain, res.get("qa"), "Video", prod)
    if not auto and not held and not _send_telegram(kind, day, version, res, previews, body, warn, rel_url,
                                                    job["feedback"]):
        mailer.send_html(subject, body, text, attachments=[(str(p), "video/mp4") for p in previews])
    prod["versions"].append({"version": version, "created": datetime.now(timezone.utc).isoformat(), "held": held,
                             "feedback": job["feedback"], "release": rel_url, "topic_id": topic.get("id"),
                             "improve": _improve(res, explain, res.get("qa")),
                             "title_de": res["de"].get("title"), "title_en": res["en"].get("title")})
    prod["status"] = "awaiting_approval"
    fl["prod"].write_text(json.dumps(prod, ensure_ascii=False, indent=2))
    fl["fb"].unlink(missing_ok=True)
    fl["fail"].unlink(missing_ok=True)
    if auto:
        from . import check_reply, telegram
        name = "Erklärvideo" if explain else "Bug des Tages"
        prod["status"] = "approved"
        prod["approved"] = {"version": version, "received": datetime.now(timezone.utc).isoformat(),
                            "note": "automatisch nach Änderung (Freigabe war im Feedback enthalten)"}
        fl["prod"].write_text(json.dumps(prod, ensure_ascii=False, indent=2))
        try:
            telegram.send(f"✅ <b>{html.escape(name)} v{version}</b> mit deiner Änderung fertig und – wie gewünscht – "
                          "direkt freigegeben. Videos, Titel und Beschreibung folgen.")
            telegram.send(scorecard.telegram_text(res, explain, res.get("qa")))
        except Exception as e:  # noqa: BLE001
            log("Telegram:", e)
        check_reply.do_handover(d, day, kind, prod, fl, version, name, rel_url)
    return {"kind": kind, "ok": True, "version": version, "title": res["de"].get("title"), "release": rel_url,
            "factcheck_ok": res["factcheck"].get("all_ok"), "voices": voices,
            "score": (res["reviews"] or [{}])[-1].get("score"),
            "viral": ((res.get("viral") or [{}])[-1]).get("viral_score"),
            "qa": {l: q.get("ok") for l, q in (res.get("qa") or {}).items()}}


def _storyboard_stage(job, kind, day, version, topic, res, local, fl) -> dict:
    """Stufe 1: Skript + Storyboard-Bilder zur Freigabe – ohne Stimme und Video (spart Kontingent und Minuten).
    Erst nach "ok" wird vertont und gerendert."""
    from .jobs import token as jtoken
    explain = kind == "explain"
    work = OUT / day / kind / f"v{version}"
    work.mkdir(parents=True, exist_ok=True)
    date_h = local.strftime("%d.%m.%Y")
    progress.step("Storyboard zeichnen & senden", force=True)
    sb = render.storyboard(res["de"], "de", date_h, _domains([s["url"] for s in res["sources"]]),
                           work / f"Storyboard_{kind}_v{version}.jpg")
    if os.environ.get("MAIL_DRY_RUN") == "1":  # Testlauf: Storyboard zum Ansehen ablegen
        import shutil
        (STATE / "outbox").mkdir(parents=True, exist_ok=True)
        shutil.copy(sb, STATE / "outbox" / sb.name)
    name = "Erklärvideo" if explain else "Bug des Tages"
    lines = []
    for i, sc in enumerate(res["de"].get("scenes", []), 1):
        vis = sc.get("visual", "mascot")
        if vis == "analogy":
            vis = f"Bild: {(sc.get('analogy') or {}).get('type')}"
        if (sc.get("broll_pick") or {}).get("url"):
            vis = f"{vis} + Clip: {sc.get('broll')}"
        lines.append(f"<b>{i}</b> [{html.escape(str(vis))}] {html.escape(sc.get('text', ''))}")
    viral = ((res.get("viral") or [{}])[-1]).get("viral_score", "–")
    fc = "✅ belegt" if res["factcheck"].get("all_ok") else "⚠️ Hinweise"
    lay = ((res.get("reviews") or [{}])[-1]).get("laien_score", "–")
    head = (f"🎬 <b>Storyboard {name} v{version}</b>\n{html.escape(res['de'].get('title', ''))}\n"
            f"Laien-Verständlichkeit {lay}/10 · Viralität {viral}/100 · Fakten {fc}")
    ref = {"kind": kind, "day": day}
    from . import telegram
    prod0 = json.loads(fl["prod"].read_text()) if fl["prod"].exists() else {"versions": []}
    held = _hold(kind, day, version, res, explain, None, "Storyboard", prod0)
    if held:
        pass
    elif telegram.enabled():
        telegram.send_file(sb, head + "\n\nAuf dieses Bild <b>antworten</b>: <b>ok</b> = Video produzieren, "
                           "sonst Änderungswunsch schreiben.", "photo", ref=ref)
        telegram.send(scorecard.telegram_text(res, explain), ref=ref)
        msg = "📝 <b>Sprechtext</b>\n" + "\n".join(lines)
        for i in range(0, len(msg), 3800):
            telegram.send(msg[i:i + 3800], ref=ref)
    else:
        mailer.send_html(f"{jtoken(kind, day)} Storyboard v{version}: {res['de'].get('title', '')}",
                         head.replace("\n", "<br>") + "<br><br>" + "<br>".join(lines) +
                         "<br><br>Antworte mit ok (Video produzieren) oder deinem Änderungswunsch.",
                         re.sub(r"<[^>]+>", "", "\n".join(lines)), attachments=[(str(sb), "image/jpeg")])
    prod = job["prod"]
    prod["versions"].append({"version": version, "storyboard": True, "held": held,
                             "created": datetime.now(timezone.utc).isoformat(),
                             "feedback": job["feedback"], "release": "", "topic_id": topic.get("id"),
                             "improve": _improve(res, explain),
                             "title_de": res["de"].get("title"), "title_en": res["en"].get("title")})
    prod["status"] = "awaiting_approval"
    fl["prod"].write_text(json.dumps(prod, ensure_ascii=False, indent=2))
    fl["fb"].unlink(missing_ok=True)
    fl["fail"].unlink(missing_ok=True)
    return {"kind": kind, "ok": True, "version": version, "storyboard": True, "title": res["de"].get("title"),
            "factcheck_ok": res["factcheck"].get("all_ok"), "viral": viral}


def _send_telegram(kind, day, version, res, previews, body_html, warn, rel_url, feedback) -> bool:
    """Freigabe per Telegram: Video DE mit Knöpfen, Video EN, ausführlicher Bericht als HTML-Datei."""
    from . import telegram
    if not telegram.enabled():
        return False
    try:
        name = "Erklärvideo" if kind == "explain" else "Bug des Tages"
        ref = {"kind": kind, "day": day}
        last_v = (res.get("viral") or [{}])[-1]
        qa = res.get("qa") or {}
        qa_txt = " · ".join(f"{l.upper()} {'✅' if q.get('ok') else '⚠️'}" for l, q in qa.items()) or "–"
        fc = "✅ belegt" if res["factcheck"].get("all_ok") else "⚠️ Hinweise"
        cap = (f"<b>{html.escape(name)} v{version} zur Freigabe</b>{' ⚠️' if warn else ''}\n"
               f"{html.escape(res['de'].get('title', ''))}\n\n"
               f"Viralität {last_v.get('viral_score', '–')}/100 · Fakten {fc} · Prüfer {qa_txt}"
               + (f"\nDein Feedback: <i>{html.escape(feedback[:200])}</i>" if feedback else "")
               + "\n\nAuf dieses Video <b>antworten</b> (nach links wischen):\n✅ <b>ok</b> = freigeben\n"
                 "✏️ sonst einfach den Änderungswunsch schreiben\n⏱ Deine Antwort wird in ca. 1 Minute verarbeitet.")
        buttons = None  # Knöpfe brauchen einen Server für sofortige Reaktion – Antworten funktionieren zuverlässig
        de = next((p for p in previews if "_de_" in p.name), previews[0])
        en = next((p for p in previews if "_en_" in p.name), None)
        telegram.send_file(de, cap, "video", buttons=buttons, ref=ref)
        telegram.send(scorecard.telegram_text(res, kind == "explain", res.get("qa")), ref=ref)
        if en:
            telegram.send_file(en, f"🇬🇧 {html.escape(res['en'].get('title', ''))}", "video", ref=ref)
        rep = Path(previews[0]).parent / f"Bericht_{'Erklaer' if kind == 'explain' else 'Bug'}_{day}_v{version}.html"
        rep.write_text(f"<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' "
                       f"content='width=device-width'></head><body>{body_html}</body></html>")
        telegram.send_file(rep, "📄 Skript, Faktencheck, Agenten-Kette, YouTube-Texte"
                           + (f" · <a href=\"{rel_url}\">Release</a>" if rel_url else ""), "document", ref=ref)
        return True
    except Exception as e:  # noqa: BLE001
        print("Telegram-Freigabe fehlgeschlagen, nutze Mail:", llm.redact(str(e)))
        return False


def main() -> int:
    from .jobs import files as jfiles, pending_jobs
    local = datetime.now(timezone.utc).astimezone(BERLIN)
    from .jobs import backfill_days
    days = [os.environ["DAY"]] if os.environ.get("DAY") else [local.strftime("%Y-%m-%d"), *backfill_days()]
    only = os.environ.get("ONLY_KIND")
    jobs = [(dy, j) for dy in days for j in pending_jobs(dy) if not only or j["kind"] == only]
    day = jobs[0][0] if jobs else days[0]
    status = {"stage": "produce", "day": day, "started": datetime.now(timezone.utc).isoformat(), "ok": False,
              "jobs": []}
    if not jobs:
        print("Nichts zu produzieren.")
        return 0
    rc = 0
    from .jobs import llm_cooldown
    if jobs and llm_cooldown():
        # Reine Ton-/Render-Aufträge (Skript bleibt) brauchen keine KI-Texte und laufen trotzdem
        jobs = [(dy, j) for dy, j in jobs if j.get("reuse_script")]
        if not jobs:
            log("Gemini-Kontingent erschöpft – Pause, nächster Versuch automatisch in spätestens einer Stunde")
            return 0
    names = {"threat": "Bug des Tages", "explain": "Erklärvideo"}
    for i, (day, job) in enumerate(jobs):  # heute zuerst (Bug des Tages, dann Erklärvideo), danach Nachhol-Tage
        d = STATE / day
        progress._write({"_queue": {"items": [f"{dy} {names[j['kind']]}" for dy, j in jobs[i + 1:]],
                                    "updated": datetime.now(timezone.utc).isoformat()}}) if len(jobs) > 1 else None
        try:
            status["jobs"].append(run_job(job, day, local))
            progress.done(True)
        except Exception as e:  # noqa: BLE001
            progress.done(False, str(e))
            rc = 1
            err = llm.redact(f"{type(e).__name__}: {e}")
            trace = llm.redact(traceback.format_exc()[-2500:])
            print(trace, file=sys.stderr)
            status["jobs"].append({"kind": job["kind"], "ok": False, "error": err, "trace": trace})
            fail_f = jfiles(d, job["kind"])["fail"]
            quota = "HTTP 429" in err or "HTTP 503" in err  # Gemini-Kontingent erschöpft: kein echter Fehler, später neu
            if quota:
                from datetime import timedelta
                (STATE / "llm_cooldown.json").write_text(json.dumps(
                    {"until": (datetime.now(timezone.utc) + timedelta(minutes=60)).isoformat()}))
                break  # weitere Videos im selben Lauf würden am selben Kontingent scheitern
            cnt = (json.loads(fail_f.read_text()).get("count", 0) if fail_f.exists() else 0) + (0 if quota else 1)
            fail_f.write_text(json.dumps({"count": cnt, "error": err}, ensure_ascii=False))
            try:
                from . import notify
                notify.send(f"❌ [BITEY-FEHLER-{day}] Produktion ({job['kind']}) fehlgeschlagen",
                            f"<code>{html.escape(err[:1500])}</code>", err, important=True)
            except Exception:  # noqa: BLE001
                pass
    status["ok"] = rc == 0
    status["finished"] = datetime.now(timezone.utc).isoformat()
    # Kurzfassung des letzten Jobs oben (Kompatibilität)
    last = status["jobs"][-1] if status["jobs"] else {}
    for k in ("version", "title", "release", "factcheck_ok", "voices", "score", "viral", "qa", "error"):
        if k in last:
            status[k] = last[k]
    (STATE / "status").mkdir(parents=True, exist_ok=True)
    (STATE / "status" / "produce.json").write_text(json.dumps(status, ensure_ascii=False, indent=2))
    if len(jobs) > 1:
        progress.clear_queue()
    try:
        from . import plan
        plan.refresh()
    except Exception as e:  # noqa: BLE001
        print("Upload-Plan:", e)
    return rc


if __name__ == "__main__":
    sys.exit(main())
