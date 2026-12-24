"""Instagram-Reichweiten-Agent (wie der LinkedIn-Agent, nur für Instagram).

Einmal pro Woche (Freitag früh):
  1. sucht mit Gemini + Google-Suche aktive Security-/Tech-Accounts auf Instagram (DE für @bitey_bug_de,
     EN für @bitey_bug_en) – bevorzugt mittelgroße Accounts mit aktiver Community statt riesiger Accounts
     ohne Engagement,
  2. prüft, ob es die Handles wirklich gibt (Profilseite liefert kein 404),
  3. merkt sich, was schon vorgeschlagen wurde (keine Wiederholungen), und
  4. schickt per Telegram: Accounts zum Folgen/Kommentieren + Kommentar-Bausteine zu den Videos der Woche.

Zusätzlich liefert comment_ideas() bei jeder Video-Übergabe 2 fertige Mehrwert-Kommentare, die man unter
Reels großer Accounts zum selben Thema posten kann.
Kostenlos: Gemini-Gratisstufe + Telegram. Keine Instagram-Anmeldung, kein automatisches Folgen/Kommentieren.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

STATE = Path(__file__).resolve().parent.parent / "state"
FILE = STATE / "instagram" / "accounts.json"
PER_LANG = 6

ASK = {
    "de": ("deutschsprachige Instagram-Accounts (Deutschland/Österreich/Schweiz) zu IT-Sicherheit, Betrugsmaschen, "
           "Phishing-Warnungen, Datenschutz, Handy-/PC-Tipps und Technik-Erklärungen für Laien – z. B. Verbraucherschutz-"
           "Portale, Faktenchecker, Tech-Redaktionen, Security-Creator, Polizei-Präventionsaccounts"),
    "en": ("English-language Instagram accounts about cybersecurity, scams, phishing, privacy, hacking explained "
           "and tech tips for everyday users – security creators and educators with active comment sections"),
}


def _load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except Exception:  # noqa: BLE001
        return {"suggested": {}, "runs": []}


def _save(d: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2))


def _handle(x: str) -> str:
    x = str(x).strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", x)
    h = (m.group(1) if m else x).lstrip("@").strip("/")
    return h.lower() if re.fullmatch(r"[A-Za-z0-9._]{2,30}", h) else ""


def exists(handle: str) -> bool | None:
    """True = Profil gefunden, False = gibt es nicht (404), None = Instagram hat die Prüfung blockiert."""
    try:
        r = requests.get(f"https://www.instagram.com/{handle}/", timeout=15, allow_redirects=True,
                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "de,en"})
    except requests.RequestException:
        return None
    if r.status_code == 404:
        return False
    if r.status_code != 200:
        return None
    t = r.text[:200000]
    if "Sorry, this page isn" in t or "Diese Seite ist leider nicht verfügbar" in t:
        return False
    return True if f'"{handle}' in t.lower() or f"@{handle}" in t.lower() or "og:title" in t else None


def find(lang: str, exclude: list[str], log=print) -> list[dict]:
    from . import llm
    prompt = (
        f"Recherchiere mit der Google-Suche aktuelle, aktive {ASK[lang]}.\n"
        "Ziel: Ein kleiner Security-Erklärkanal will dort früh unter neuen Reels hilfreiche Kommentare schreiben, "
        "um Reichweite zu gewinnen. Bevorzuge Accounts, die regelmäßig (mind. wöchentlich) Reels posten und deren "
        "Kommentarspalten aktiv sind; mische große (über 100.000 Follower) und mittelgroße (10.000–100.000). "
        "Meide Accounts mit vielen Followern, aber kaum Interaktion, Spam-/Giveaway-Accounts, Hacker-Dienstleister "
        "und Accounts, die illegale Hacking-Angebote machen.\n"
        f"Nicht erneut vorschlagen: {', '.join(exclude[:80]) or '–'}\n"
        f"Nenne 10 Accounts. Antworte NUR mit JSON: {{\"accounts\": [{{\"handle\": \"exakter Instagram-Nutzername ohne @\", "
        "\"name\": \"Name\", \"followers\": \"ungefähre Followerzahl laut Quelle oder leer\", "
        "\"why\": \"warum passend, max. 12 Wörter\", \"source\": \"URL, die den Account belegt\"}]}}"
    )
    try:
        text, srcs, _ = llm.generate_grounded(prompt)
    except Exception as e:  # noqa: BLE001
        log(f"Instagram-Agent: Recherche {lang} fehlgeschlagen: {str(e)[:120]}")
        return []
    m = re.search(r"\{.*\}", text, re.S)
    try:
        items = json.loads(m.group(0)).get("accounts", []) if m else []
    except ValueError:
        items = []
    out, seen = [], set(exclude)
    for it in items:
        h = _handle(it.get("handle", ""))
        if not h or h in seen or h.startswith("bitey"):
            continue
        seen.add(h)
        ok = exists(h)
        if ok is False:
            log(f"Instagram-Agent: @{h} existiert nicht – verworfen")
            continue
        out.append({"handle": h, "name": str(it.get("name", ""))[:60], "followers": str(it.get("followers", ""))[:20],
                    "why": str(it.get("why", ""))[:120], "checked": ok is True, "lang": lang})
        if len(out) >= PER_LANG:
            break
    return out


def _week_topics() -> list[dict]:
    """Titel + Kernaussage der Videos der letzten 7 Tage (für Kommentar-Bausteine)."""
    out = []
    for d in sorted(STATE.glob("20??-??-??"))[-7:]:
        for name in ("script_v*.json", "explain_script_v*.json"):
            files = sorted(d.glob(name), key=lambda p: int(re.sub(r"\D", "", p.stem.rsplit("_v", 1)[-1]) or 0))
            if files:
                try:
                    s = json.loads(files[-1].read_text())
                    out.append({"day": d.name, "de": s.get("de", {}).get("title", ""), "en": s.get("en", {}).get("title", ""),
                                "fixed": s.get("de", {}).get("fixed") or [], "mit": s.get("de", {}).get("mitigations") or []})
                except Exception:  # noqa: BLE001
                    pass
    return out[-6:]


def comment_ideas(script: dict, lang: str) -> list[str]:
    """2 Mehrwert-Kommentare für Reels anderer Accounts zum selben Thema (kein Eigenwerbung-Spam)."""
    from . import llm
    s = script.get(lang) or {}
    if not s:
        return []
    facts = {k: s.get(k) for k in ("title", "fixed", "mitigations", "affected") if s.get(k)}
    facts["text"] = " ".join(sc.get("text", "") for sc in s.get("scenes", []))[:900]
    prompt = (
        f"Schreibe 2 kurze Instagram-Kommentare auf {'Deutsch' if lang == 'de' else 'Englisch'} (je max. 160 Zeichen), "
        "die man unter Reels ANDERER Security-Accounts zum selben Thema posten kann. Jeder Kommentar liefert einen "
        "konkreten Mehrwert aus den Fakten (z. B. genaue Fix-Version, Sofortmaßnahme), freundlich, per du, max. 1 Emoji, "
        "KEINE Eigenwerbung, kein Link, kein 'folgt mir', keine Hashtags. Nur belegte Fakten aus FAKTEN.\n"
        f"FAKTEN: {json.dumps(facts, ensure_ascii=False)}\n"
        'Antworte als JSON {"comments": ["...", "..."]}'
    )
    try:
        d, _ = llm.generate_json(prompt)
        return [str(c)[:200] for c in (d.get("comments") or [])][:2]
    except Exception:  # noqa: BLE001
        return []


def weekly(log=print, force: bool = False) -> None:
    from . import telegram
    d = _load()
    ok_runs = [r for r in d.get("runs", []) if sum((r.get("n") or {}).values()) > 0]
    if not force and ok_runs and (datetime.now(timezone.utc) - datetime.fromisoformat(ok_runs[-1]["time"])).days < 6:
        log("Instagram-Agent: diese Woche schon erledigt")
        return
    sug = d.setdefault("suggested", {})
    found = {}
    for lang in ("de", "en"):
        found[lang] = find(lang, list(sug.keys()), log=log)
        for a in found[lang]:
            sug[a["handle"]] = {**a, "date": datetime.now(timezone.utc).date().isoformat()}
    d.setdefault("runs", []).append({"time": datetime.now(timezone.utc).isoformat(),
                                     "n": {k: len(v) for k, v in found.items()}})
    d["runs"] = d["runs"][-20:]
    _save(d)
    if not any(found.values()):
        log("Instagram-Agent: keine neuen Accounts gefunden")
        return
    lines = ["📸 <b>Instagram-Agent: diese Woche folgen & kommentieren</b>",
             "Je Account: neue Reels in der ersten Stunde mit echtem Mehrwert kommentieren (3–5 pro Tag, ca. 10 Min.)."]
    for lang, flag, me in (("de", "🇩🇪", "@bitey_bug_de"), ("en", "🇬🇧", "@bitey_bug_en")):
        if not found[lang]:
            continue
        lines.append(f"\n{flag} <b>mit {me}</b>")
        for a in found[lang]:
            fol = f" · {html.escape(a['followers'])}" if a["followers"] else ""
            chk = "" if a["checked"] else " (Handle nicht prüfbar – Häkchen beachten)"
            lines.append(f"• <a href=\"https://www.instagram.com/{a['handle']}/\">@{html.escape(a['handle'])}</a>"
                         f"{fol} – {html.escape(a['why'])}{chk}")
    topics = _week_topics()
    if topics:
        lines.append("\n💬 <b>Kommentar-Bausteine aus deinen Videos der Woche</b> (passend unter fremde Reels zum Thema):")
        for t in topics[-3:]:
            fx = ", ".join(t["fixed"][:4])
            tip = f"Update auf {fx}" if fx else (t["mit"][0] if t["mit"] else "")
            if tip:
                lines.append(f"• {html.escape(t['de'][:60])}: <code>Wichtig dazu: {html.escape(tip)} 🐞</code>")
    lines.append("\nKein automatisches Folgen/Kommentieren – das machst du selbst (sonst drohen Instagram-Sperren).")
    telegram.send("\n".join(lines))
    log(f"Instagram-Agent: {sum(len(v) for v in found.values())} Accounts gesendet")
