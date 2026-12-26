"""Beat-Agent: mehr Bildwechsel in Bitey-Szenen (Review 23.12.: ~75 % der Frames zeigten nur Bitey auf dunklem Grund).

Spitzen-Shorts wechseln alle 1,5–3 s sichtbar das Bild. Bitey-Szenen dauern oft 5–8 s. Der Beat-Agent teilt jede
Bitey-Szene in Takte (an Satzgrenzen, spätestens alle ~2,4 s) und gibt jedem Takt
  • eine eigene Überschrift (Stichwort des Satzes – aus dem Skript „beat_keywords“, sonst automatisch gewählt),
  • einen eigenen Bildausschnitt (harter, kurzer Zoom-/Schwenk-Schnitt wie bei Jump-Cuts) und
  • passend zur Aussage eine Bitey-Anzeige (Warnung / Schild / Fragezeichen).
Texte bleiben ruhig lesbar: ein Stichwort steht mindestens BEAT_MIN Sekunden.
"""
from __future__ import annotations

import re

BEAT_MIN, BEAT_MAX = 1.6, 2.6

_STOP = {
    "der", "die", "das", "dein", "deine", "deinen", "deinem", "deiner", "ein", "eine", "einen", "einem", "einer", "und",
    "oder", "aber", "denn", "weil", "dass", "wenn", "dann", "also", "auch", "noch", "nur", "schon", "jetzt", "hier",
    "dort", "sich", "nicht", "kein", "keine", "mehr", "sehr", "ganz", "alle", "alles", "diese", "dieser", "dieses",
    "deshalb", "nochmal", "genau", "einfach", "wirklich", "immer", "heute", "damit", "dabei", "darum", "sofort",
    "the", "and", "your", "you", "that", "this", "with", "from", "they", "their", "what", "when", "then", "just",
    "really", "right", "here", "there", "because", "about", "into", "now", "still", "even", "every", "that's",
    "bitey", "know", "bite", "sleep", "tight", "werden", "wurde", "haben", "hatte", "kann", "können", "muss", "müssen",
    "should", "could", "would", "have", "will", "von", "vom", "mit", "für", "bei", "nach", "über", "unter", "durch",
    "gegen", "ohne", "beim", "zum", "zur", "mal", "etwas", "nichts", "man", "wird", "sind", "ist", "war", "hat",
    "weiß", "macht", "gibt", "geht", "nennt", "kennen", "kennt", "called", "knows", "know", "makes", "does",
}
_ALERT = re.compile(r"(?i)(gefahr|angriff|hacker|lücke|gestohlen|stehlen|warn|achtung|kriminell|betrug|danger|attack|"
                    r"hack|steal|stolen|scam|exploit|risk|risiko|übernehm|takeover)")
_SAFE = re.compile(r"(?i)(update|schütz|schutz|sicher|aktivier|install|passwort ändern|protect|safe|secure|enable|"
                   r"patch|fix|2fa|zwei-faktor)")
_ASK = re.compile(r"\?\s*$")


def _clean(w: str) -> str:
    w = re.sub(r"^[^\wÄÖÜäöüß0-9.]+|[^\wÄÖÜäöüß0-9.%]+$", "", w)
    return w.rstrip(".") if not re.search(r"\d\.\d", w) else w.rstrip(".")


def pick_keyword(words: list[str], lang: str, used: set[str]) -> str:
    """Stichwort eines Satzes: Zahl/Version > Fachbegriff (Großbuchstaben, Bindestrich) > längstes Hauptwort."""
    cands = []
    for i, raw in enumerate(words):
        w = _clean(raw)
        lw = w.lower()
        if lw in _STOP or lw in used or (len(w) < 4 and not re.search(r"\d", w) and not w.isupper()):
            continue
        score = 0.0
        if re.search(r"\d", w):
            score += 6 + (2 if re.search(r"\d+\.\d+", w) else 0)
        if re.fullmatch(r"[A-ZÄÖÜ0-9-]{2,}", w):  # Abkürzungen: CVE, VPN, 2FA
            score += 5
        if "-" in w and len(w) > 6:
            score += 3
        if lang == "de" and w[:1].isupper() and i > 0:  # deutsches Hauptwort (nicht Satzanfang)
            score += 3
        score += min(len(w), 14) / 4
        cands.append((score, i, w))
    if not cands:
        return ""
    cands.sort(key=lambda x: (-x[0], x[1]))
    _, i, w = cands[0]
    if re.match(r"^\d", w) and i > 0:  # „27.3.1“ → „iOS 27.3.1“
        prev = _clean(words[i - 1])
        if prev and prev.lower() not in _STOP and len(prev) <= 12 and not re.search(r"\d", prev):
            w = f"{prev} {w}"
    if w[:1].islower() and not re.search(r"\d", w):
        w = w[:1].upper() + w[1:]
    return w[:24]


_PRON = {"ich", "du", "wir", "ihr", "er", "sie", "es", "i", "we", "you", "he", "she", "it", "mein", "my"}


def _valid(k: str) -> bool:
    """Stichwort taugt als Überschrift: kein Pronomen-/Füllwort-Satzanfang wie „Ich sehe“ (26.12.)."""
    ws = [_clean(w).lower() for w in k.split() if _clean(w)]
    return bool(ws) and not any(w in _PRON for w in ws) and not all(w in _STOP for w in ws)


def _display(text: str, base: str) -> str:
    if _ASK.search(text):
        return "question"
    if _SAFE.search(text):
        return "shield"
    if _ALERT.search(text):
        return "alert"
    return base


def plan(scene: dict, words: list[dict], lang: str) -> list[dict]:
    """Takte einer Bitey-Szene: [{"t": Start relativ zur Szene, "kw": Überschrift, "frame": 0..3, "display": …}]."""
    s0, s1 = scene["start"], scene["end"]
    if s1 - s0 < 2 * BEAT_MIN or scene.get("visual", "mascot") != "mascot":
        return []
    ws = [w for w in words if s0 - 0.02 <= w["start"] < s1]
    if len(ws) < 4:
        return []
    # Satzgrenzen als bevorzugte Schnittpunkte
    cuts = [s0]
    for a, b in zip(ws, ws[1:]):
        if re.search(r"[.!?:]$", a["text"].strip()) and b["start"] - cuts[-1] >= BEAT_MIN and s1 - b["start"] >= BEAT_MIN:
            cuts.append(b["start"])
    # zu lange Takte an Wortgrenzen weiter teilen
    out_cuts = [cuts[0]]
    for i, c in enumerate(cuts):
        end = cuts[i + 1] if i + 1 < len(cuts) else s1
        cur = c
        while end - cur > BEAT_MAX + 0.4:
            nxt = next((w["start"] for w in ws if w["start"] >= cur + BEAT_MAX - 0.3 and end - w["start"] >= BEAT_MIN), None)
            if nxt is None:
                break
            out_cuts.append(nxt)
            cur = nxt
        if i + 1 < len(cuts):
            out_cuts.append(cuts[i + 1])
    out_cuts = sorted(set(round(x, 3) for x in out_cuts))
    given = [str(k)[:24] for k in (scene.get("beat_keywords") or []) if _valid(str(k))]
    used = {scene.get("keyword", "").lower()} | {_clean(x).lower() for x in scene.get("keyword", "").split()}
    beats = []
    for i, c in enumerate(out_cuts):
        end = out_cuts[i + 1] if i + 1 < len(out_cuts) else s1
        bw = [w["text"] for w in ws if c - 0.02 <= w["start"] < end]
        text = " ".join(bw)
        if i == 0:
            kw = scene.get("keyword", "")
        elif i - 1 < len(given):
            kw = given[i - 1]
        else:
            kw = pick_keyword(bw, lang, used) or beats[-1]["kw"]
        used.add(kw.lower())
        same = bool(beats) and kw == beats[-1]["kw"]
        beats.append({"t": round(c - s0, 3), "kw": kw, "frame": i % 4, "same": same,
                      "display": scene.get("display", "shield") if i == 0 else _display(text, scene.get("display", "shield"))})
    return beats if len(beats) > 1 else []


# Bildausschnitte je Takt: (Zoom, Versatz x, Versatz y) – „Kamera“ springt wie bei Jump-Cuts
FRAMES = [(1.0, 0, 0), (1.12, -70, -30), (1.06, 80, 10), (1.16, 0, -60)]


def current(beats: list[dict], age: float) -> tuple[int, dict | None, float]:
    """Index, Takt und Alter im Takt."""
    if not beats:
        return -1, None, age
    k = max(i for i, b in enumerate(beats) if b["t"] <= age + 1e-6) if age >= beats[0]["t"] else 0
    return k, beats[k], age - beats[k]["t"]


def values(beats: list[dict], age: float) -> tuple[float, float, float]:
    """(Zoom, x, y) des Bildausschnitts; Wechsel in 0,12 s (weich genug, dass nichts ruckelt)."""
    k, b, a = current(beats, age)
    if b is None:
        return 1.0, 0.0, 0.0
    z1, x1, y1 = FRAMES[b["frame"]]
    if k > 0 and a < 0.12:
        z0, x0, y0 = FRAMES[beats[k - 1]["frame"]]
        e = a / 0.12
        e = e * e * (3 - 2 * e)
        z1, x1, y1 = z0 + (z1 - z0) * e, x0 + (x1 - x0) * e, y0 + (y1 - y0) * e
    return z1, x1, y1


def transform(z: float, x: float, y: float) -> str:
    if z == 1.0 and x == 0 and y == 0:
        return ""
    return f'transform="translate({540 + x:.1f} {960 + y:.1f}) scale({z:.4f}) translate(-540 -960)"'
