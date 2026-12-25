"""Bild-Text-Prüfer: Alles, was im Video als Punkt/Schritt/Liste eingeblendet wird, muss in derselben Szene auch
gesprochen werden – und eine angekündigte Anzahl ("3 Schritte") muss zur Zahl der gezeigten Punkte passen.
Läuft ohne KI (schnell, kostet keine Minuten); gefundene Mängel gehen als Pflicht-Korrektur in die Qualitätsschleife."""
from __future__ import annotations

import re

NUM = {"zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
COUNT_RE = re.compile(r"\b(\d|zwei|drei|vier|fünf|sechs|two|three|four|five|six)\s+(?:\w+\s+)?"
                      r"(schritte|schritten|tipps|punkte|dinge|gründe|wege|regeln|fragen|steps|tips|things|ways|rules)\b",
                      re.I)
STOP = {"und", "oder", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "mit", "für", "auf", "von",
        "zu", "im", "in", "an", "the", "and", "or", "a", "an", "of", "to", "for", "on", "your", "deine", "dein",
        "sofort", "jetzt", "immer", "alle", "alles", "nur", "mehr", "nicht", "kein", "keine"}


def _stems(s: str) -> list[str]:
    return [w[:5] for w in re.findall(r"[a-zäöüß0-9]+", s.lower()) if len(w) >= 4 and w not in STOP]


def _spoken(item: str, text: str) -> bool:
    st = _stems(item)
    if not st:
        return True
    have = set(_stems(text))
    hits = sum(1 for w in st if w in have)
    return hits >= max(1, (len(st) + 1) // 2)


def _items(sc: dict, script: dict) -> tuple[str, list[str]]:
    v = sc.get("visual")
    if v == "flow":
        return "Schritt", [x for x in sc.get("steps") or [] if isinstance(x, str)]
    if v == "list":
        return "Punkt", [x for x in sc.get("items") or [] if isinstance(x, str)]
    if v == "mitigations":
        return "Gegenmaßnahme", [x for x in (script.get("mitigations") or [])[:4] if isinstance(x, str)]
    if v == "compare":
        return "Spalte", [c.get("title", "") for c in sc.get("columns") or [] if isinstance(c, dict)]
    return "", []


def check(script: dict) -> list[str]:
    issues = []
    scenes = script.get("scenes") or []
    for i, sc in enumerate(scenes):
        if sc.get("visual") == "cta":
            continue
        label, items = _items(sc, script)
        text = sc.get("text", "")
        for it in items:
            if not _spoken(it, text):
                issues.append(f"Szene {i + 1}: {label} „{it}“ wird eingeblendet, aber nicht gesprochen – "
                              f"im Sprechtext dieser Szene nennen")
        for m in COUNT_RE.finditer(text):
            n = int(m.group(1)) if m.group(1).isdigit() else NUM[m.group(1).lower()]
            # angekündigte Punkte gehören zu dieser oder der nächsten Szene mit Einblendung
            target = items or next((_items(s2, script)[1] for s2 in scenes[i + 1:i + 3] if _items(s2, script)[1]), [])
            if target and n != len(target):
                issues.append(f"Szene {i + 1}: „{m.group(0)}“ angekündigt, eingeblendet sind aber {len(target)} – "
                              f"Anzahl angleichen")
            elif not target:
                issues.append(f"Szene {i + 1}: „{m.group(0)}“ angekündigt, aber keine passende Liste/Schritte "
                              f"eingeblendet – als Liste oder Schritte zeigen und alle nennen")
    return issues


def sync_panels(script: dict) -> list[str]:
    """Maßnahmen-Grafik zeigt script["mitigations"], der Text-Redakteur schreibt aber Sprechtext und Szenen-„items“ um.
    25.12.: eingeblendet „System auf Fernzugriffs-Tools prüfen“, gesprochen „jeden Drittanbieter-Download prüfen“
    (die Szene hatte die passenden items, die Grafik nahm die alte Liste). Regel: Was gesprochen wird, wird gezeigt –
    sind die Szenen-items gesprochen und die Liste nicht, ersetzt die Szenen-Liste die Grafik-Liste; sonst
    übernimmt die Szene die Grafik-Liste (eine Quelle, keine zwei abweichenden Listen)."""
    fixes = []
    for i, sc in enumerate(script.get("scenes") or []):
        if sc.get("visual") != "mitigations":
            continue
        text = sc.get("text", "")
        mit = [x for x in (script.get("mitigations") or [])[:4] if isinstance(x, str) and x.strip()]
        its = [x for x in (sc.get("items") or [])[:4] if isinstance(x, str) and x.strip()]
        mit_ok = bool(mit) and all(_spoken(x, text) for x in mit)
        its_ok = bool(its) and all(_spoken(x, text) for x in its)
        if its_ok and not mit_ok:
            script["mitigations"] = [str(x)[:34] for x in its]
            fixes.append(f"Szene {i + 1}: Maßnahmen-Grafik zeigt jetzt die gesprochenen Punkte ({'; '.join(its)})")
        elif mit and its != mit:
            sc["items"] = list(mit)
    return fixes
