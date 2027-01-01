"""Marken-Wächter: sorgt dafür, dass jedes Video sofort als Bitey erkennbar ist.

Regelbasiert (keine KI nötig, damit es zuverlässig ist): fester Abschluss, Titel-Signatur, Pflicht-Hashtags,
Länge der Einblendungen, verbotene Floskeln, Maskottchen am Anfang und Ende. Korrigiert automatisch und
protokolliert jede Korrektur für die Freigabe-Mail."""
from __future__ import annotations

import re

SLOGAN = "Know the bite. Sleep tight."  # ein Slogan für beide Kanäle (gewählt 14.12.2026)
SIGNOFF = {("threat", "de"): SLOGAN, ("threat", "en"): SLOGAN,
           ("explain", "de"): "Wieder was gelernt.", ("explain", "en"): "Now you know."}
TITLE_TAG = {("threat", "de"): "Bitey", ("threat", "en"): "Bitey",
             ("explain", "de"): "Bitey erklärt", ("explain", "en"): "Bitey explains"}
HASHTAGS = {("threat", "de"): ["#Bitey", "#cybersecurity", "#itsicherheit"], ("threat", "en"): ["#Bitey", "#cybersecurity", "#infosec"],
            ("explain", "de"): ["#BiteyErklärt", "#cybersecurity", "#itsicherheit"],
            ("explain", "en"): ["#BiteyExplains", "#cybersecurity", "#infosec"]}
FLOSKELN = {"de": [r"\bin der heutigen zeit\b", r"\bheute geht es um\b", r"\bhallo (und )?willkommen\b",
                   r"\bliebe zuschauer\b", r"\bvergiss nicht zu abonnieren\b", r"\bin diesem video\b"],
            "en": [r"\bin today'?s video\b", r"\bhey guys\b", r"\bwelcome back\b", r"\bdon'?t forget to subscribe\b",
                   r"\bin this video\b"]}
KEYWORD_MAX = 22
# Fester Abschluss-Aufruf nach jedem Video (Vorgabe Nutzer 19.12.2026), eigene Szene mit Like/Abo/Kommentar-Animation
CTA = {("threat", "de"): "Für mehr solcher Security-Bugs lasst gerne ein Like und ein Abo da. Und falls ihr noch mehr "
                         "Beispiele habt, kommentiert gerne unter dem Video.",
       ("threat", "en"): "For more security bugs like this, leave a like and subscribe. And if you know more examples, "
                         "drop them in the comments.",
       ("explain", "de"): "Für mehr solcher Erklärvideos zu Cybersecurity-Themen lasst gerne ein Like oder ein Abo da. "
                          "Und schreibt in die Kommentare, welches Thema ihr im nächsten Video sehen möchtet.",
       ("explain", "en"): "For more cybersecurity explainers, leave a like or subscribe. And tell us in the comments "
                          "which topic you want to see next."}
CTA_KEYWORD = {"de": "Like, Abo & Kommentar", "en": "Like & Subscribe"}
CTA_SECONDS = 14  # Puffer für die Sprechzeit des Aufrufs
# Ziel-Sprechzeit OHNE festen Abschluss-Aufruf (Lernsession 01.01.2027): Analytics 21.–31.12. (DE+EN, je 16 Videos):
# Videos ≤ 37 s wurden im Median zu 47 % angesehen, längere nur zu 41 %; Aufrufe fallen mit der Länge (r = −0,35 / −0,55);
# die absolute Sehdauer bleibt bei ~17 s. Dazu war „Länge zu kurz“ der häufigste Abnahme-Rückläufer der Woche.
# Vorher 30–42 / 40–50 s. Ein Wert für alle Agenten, damit Skript, Redaktion, Abnahme und Prüfer dasselbe wollen.
LENGTH = {"threat": (26, 34), "explain": (32, 40)}
WPS = 2.45  # Sprechtempo (Wörter/s), gemessen 25.12.


def length_text(kind: str) -> str:
    """z. B. „26–34 s ≈ 64–83 Wörter“ (Sprechzeit ohne Abschluss-Aufruf)."""
    lo, hi = LENGTH[kind]
    return f"{lo}–{hi} s ≈ {round(lo * WPS)}–{round(hi * WPS)} Wörter"


STOP = {"de": {"im", "in", "am", "an", "auf", "aus", "bei", "mit", "nach", "von", "vom", "zu", "zum", "zur", "für", "über",
               "unter", "per", "durch", "gegen", "ohne", "um", "und", "oder", "aber", "der", "die", "das", "den", "dem",
               "des", "ein", "eine", "einen", "einem", "einer", "ist", "sind", "wird", "werden", "hat", "kann", "so", "wie",
               "als", "wenn", "dass", "noch", "sehr", "ganz", "&"},  # „nicht“/„mehr“ NIE abschneiden: kehrt die Aussage um
        "en": {"in", "on", "at", "by", "of", "to", "for", "with", "from", "via", "and", "or", "but", "the", "a", "an",
               "is", "are", "can", "will", "has", "as", "if", "that", "very", "&"}}  # "not"/"more" bleiben


def headline_safe(kw: str, lang: str) -> str:
    """Letzte Sicherung, falls der Überschriften-Agent ausfällt: kein Halbsatz-Ende (z. B. 'Cisco-Firewalls im')."""
    words = kw.strip().rstrip(" ,:–-").split()
    while len(words) > 1 and words[-1].lower().strip(".,:;!?") in STOP[lang]:
        words.pop()
    return " ".join(words)


def _strip_signoff(text: str) -> str:
    # vorhandene (auch abgewandelte) Abschlüsse entfernen, damit genau einer übrig bleibt
    prev = None
    while prev != text:  # auch mehrfach/ohne "– KEV" (z. B. "Patch it. Patch it.")
        prev = text
        text = re.sub(r"\s*(patch it[.!]?|know the bite[.!,]?\s*sleep tight[.!]?|sleep tight[.!]?|wieder was gelernt[.!]?|now you know[.!]?)?\s*([–-]+\s*KEV\.?)?\s*$", "", text,
                      flags=re.I).rstrip()
    return text


_CTA_LIKE = re.compile(r"\b(like|abo|abonnier\w*|subscribe\w*|kommentar\w*|kommentiert|comments?)\b", re.I)


def _is_cta_like(text: str) -> bool:
    """Von der KI selbst geschriebene Like/Abo-Aufrufe erkennen (es gibt nur unseren festen Abschluss)."""
    return len(_CTA_LIKE.findall(text)) >= 2


# Einzelne Sätze, die nach Abschluss-Aufruf klingen (Folgen, Kommentieren, „Schreib's mir“ …)
_CTA_SENT = re.compile(r"\b(folg\w*|follow\w*|abonnier\w*|subscribe\w*|kommentar\w*|comments?|"
                       r"schreib\w*['’]?s?\s+(es\s+)?(mir|uns|in)\b|let (me|us) know|tell (me|us)|"
                       r"lass\w* (gerne )?(ein|einen) (like|abo))", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _clean_ending(sc: dict, last: bool) -> dict | None:
    """Selbst geschriebene Aufrufe/Abschlussfragen aus einer Szene entfernen, Rest (z. B. „Wieder was gelernt.“) behalten."""
    parts = [p for p in _SENT_SPLIT.split(sc.get("text", "").strip()) if p]
    keep = [p for p in parts if not _CTA_SENT.search(p)
            and not (last and p.rstrip().endswith("?") and re.search(r"\b(du|dich|dein\w*|you|your)\b", p, re.I))]
    if len(keep) == len(parts):
        return sc
    if not keep:
        return None
    return {**sc, "text": " ".join(keep)}


def strip_cta(script: dict) -> None:
    """Abschluss-Aufruf entfernen (wird immer frisch und unverändert ans Ende gesetzt) – auch selbst geschriebene,
    auch einzelne Sätze („Schreib's mir! Und folg Bitey …“) und die Zuschauerfrage in der letzten Szene."""
    starts = tuple(v[:20].lower() for v in CTA.values())
    scenes = [sc for sc in script.get("scenes") or []
              if sc.get("visual") != "cta" and not sc.get("text", "").strip().lower().startswith(starts)
              and not _is_cta_like(sc.get("text", ""))]
    out = []
    for i, sc in enumerate(scenes):
        c = _clean_ending(sc, last=i >= len(scenes) - 2) if i >= len(scenes) - 3 else sc
        if c:
            out.append(c)
    script["scenes"] = out


def add_cta(script: dict, kind: str, lang: str, question: str = "") -> None:
    """Feste Schluss-Szene: Like, Abo, Kommentar (Text wird von keinem Agenten verändert).
    Mit question (Modus "frage"): konkrete Frage zum Thema + kurzer Folgen-Aufruf."""
    strip_cta(script)
    if question:
        from .cta import text as cta_text
        script["cta_question"] = question
    scene = {
        "text": cta_text(question, kind, lang) if question else CTA[(kind, lang)], "keyword": CTA_KEYWORD[lang], "display": "shield", "expression": "happy",
        "visual": "cta", "src": [], "lines": [], "steps": [], "columns": [], "list_title": "", "items": [],
        "doors": {}, "analogy": None}
    from .cta import loop
    scenes = script.setdefault("scenes", [])
    if loop() and question and len(scenes) >= 4:
        # Endlosschleife: Aufruf nach ca. 2/3, nie als erste oder letzte Szene; das Ende gehört dem Übergang zum Hook
        at = max(2, min(len(scenes) - 1, round(len(scenes) * 2 / 3)))
        scenes.insert(at, scene)
        script["loop"] = True
    else:
        scenes.append(scene)
        script.pop("loop", None)


def enforce(script: dict, kind: str, lang: str) -> list[str]:
    """Korrigiert das Skript in place, gibt die Liste der Korrekturen zurück."""
    fixes: list[str] = []
    strip_cta(script)
    scenes = script.get("scenes") or []
    if not scenes:
        return fixes
    key = (kind, lang)
    # 1) fester Abschluss (im Schleifen-Modus nicht: das Ende geht nahtlos in den Hook über)
    last = scenes[-1]
    want = SIGNOFF[key]
    from .cta import loop
    if loop():
        base = _strip_signoff(last["text"])
        if base != last["text"]:
            last["text"] = base
            fixes.append("Schleifen-Ende: Abschluss-Slogan entfernt")
        while len(scenes) > 1 and not scenes[-1]["text"].strip():
            scenes.pop()  # Szene bestand nur aus dem Slogan
        last = scenes[-1]
        t = re.sub(r"[\s.…:,;–-]+$", "", last["text"])  # auch Komma: „übernehmen,:“ (25.12.)
        m = re.search(r"[,;–-]?\s*\b(denn|weil|und|aber|also|dass|sodass|because|and|but|so|since)\s*[:…]?$", t, re.I)
        if m:
            bridge = {"de": "Und deshalb nochmal:", "en": "That's why:"}["en" if key[1] == "en" else "de"]
            last["text"] = t[:m.start()].rstrip(" ,;–-") + ". " + bridge
        elif not last["text"].rstrip().endswith(":"):
            last["text"] = t + ":"  # offenes Ende immer als Überleitung (Stimme spricht es als Satzende)
            fixes.append("Schleifen-Ende: Bindewort am Schluss durch vollständige Überleitung ersetzt")
        # Grafik der letzten Szene (z. B. Tipps-Liste) bleibt sichtbar – nur reine Maskottchen-Szenen übernehmen den Hook-Look
        if last.get("visual", "mascot") in ("mascot", "", None):
            last["display"], last["expression"] = scenes[0].get("display", "shield"), scenes[0].get("expression", "alarm")
            last["visual"] = "mascot"
        else:
            last["display"], last["expression"] = "shield", "relief"
        want = None
    if want and not last["text"].rstrip().endswith(want):
        base = _strip_signoff(last["text"])
        if base and not base.endswith((".", "!", "?")):
            base += "."
        last["text"] = f"{base} {want}".strip()
        fixes.append(f"Abschluss vereinheitlicht: „{want}“")
    if want:
        last["display"], last["expression"] = "shield", "relief"
    # 2) Floskeln
    for sc in scenes:
        for pat in FLOSKELN[lang]:
            if re.search(pat, sc["text"], re.I):
                fixes.append(f"Floskel gefunden (bitte prüfen): „{re.search(pat, sc['text'], re.I).group(0)}“")
    # 3) Einblendungen kurz halten
    for i, sc in enumerate(scenes, 1):
        kw = sc.get("keyword", "")
        fixed = headline_safe(kw, lang)
        if fixed != kw:
            sc["keyword"] = fixed
            fixes.append(f"Überschrift Szene {i}: „{kw}“ → „{fixed}“")
    # 4) erste Szene: Maskottchen groß (Wiedererkennung in der ersten Sekunde)
    if scenes[0].get("visual", "mascot") != "mascot":
        scenes[0]["visual"] = "mascot"
        fixes.append("Szene 1 zeigt jetzt Bitey groß (Wiedererkennung)")
    # 5) Titel-Signatur
    tag = TITLE_TAG[key]
    title = (script.get("title") or "").strip()
    while True:  # vorhandene Signaturen (auch doppelte) entfernen
        t2 = re.sub(r"\s*[|–-]\s*(KEV|Bitey)( erklärt| explains)?\s*$", "", title, flags=re.I)
        if t2 == title:
            break
        title = t2
    if len(title) + len(tag) + 3 > 70:
        room = 70 - len(tag) - 3
        # nie mitten im Satz kappen (27.12.: „Wie Kriminelle deine Kreditkarte | Bitey erklärt“ – das Verb fehlte):
        # lieber am letzten Satzzeichen/Doppelpunkt/Gedankenstrich kürzen, das noch passt
        cut = max((m.start() for m in re.finditer(r"\s*(?:[:?!.]\s|\s[–-]\s)", title + " ") if 12 <= m.start() <= room),
                  default=None)
        title = title[:cut].rstrip(" :–-") if cut else title[:room].rsplit(" ", 1)[0]
        fixes.append("Titel zu lang – an der Satzgrenze gekürzt")
    new_title = f"{title} | {tag}"
    if new_title != script.get("title"):
        script["title"] = new_title
        fixes.append(f"Titel mit Signatur: „{new_title}“")
    # 6) Pflicht-Hashtags
    tags = [t if t.startswith("#") else "#" + t for t in (script.get("hashtags") or [])]
    low = {t.lower() for t in tags}
    added = [h for h in HASHTAGS[key] if h.lower() not in low]
    script["hashtags"] = (HASHTAGS[key][:1] + [t for t in tags if t.lower() != HASHTAGS[key][0].lower()]
                          + [h for h in added if h != HASHTAGS[key][0]])[:8]
    if added:
        fixes.append("Pflicht-Hashtags ergänzt: " + " ".join(added))
    return fixes


def social_platforms() -> list[str]:
    """Plattformen, auf denen die Kanäle schon existieren (z. B. ["instagram"]); per /kanal ergänzt."""
    import json
    from pathlib import Path
    try:
        return list(json.loads(Path("state/social.json").read_text()).get("platforms") or ["instagram", "tiktok"])
    except Exception:
        return []


def social_handle(lang: str = "de") -> str:
    """Kanalname für Instagram/TikTok (per Telegram /kanal gesetzt). Leer = im Abspann nicht anzeigen."""
    import json
    from pathlib import Path
    try:
        d = json.loads(Path("state/social.json").read_text())
    except Exception:
        return ""
    h = (d.get(lang) or d.get("de") or "").strip().lstrip("@")
    return f"@{h}" if h else ""
