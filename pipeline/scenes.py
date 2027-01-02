"""Bildliche Analogie-Szenen für Erklärvideos (animiert, 1080x1920, Bereich y≈600–1120).

Jede Szene: Funktion (sc, age, dur, p, accent) -> SVG. Der Szenenbild-Agent (art_director.py) wählt pro Tag
passende Typen und Beschriftungen und vermeidet Wiederholungen der letzten Tage."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

FONT = "Inter, DejaVu Sans, sans-serif"
RED, GRN, MUTE, INK = "#ff5a5f", "#4caf50", "#9fb3c8", "#0e2034"

CATALOG = {
    "doors": {"wofuer": "Zugang/Umgehung: Authentifizierung, Bypass, Zugriffskontrolle",
              "felder": {"main": "Haupteingang", "check": "was dort geprüft wird", "back": "Hintertür",
                         "inside": "was drinnen geschützt ist"}, "modes": ["normal", "bypass", "locked"]},
    "memory": {"wofuer": "Arbeitsspeicher vs. Festplatte: dateilose Malware, In-Memory-Ausführung, Speicher-Forensik",
               "felder": {"disk": "Festplatte (z. B. 'Festplatte = Notizbuch')", "ram": "Arbeitsspeicher (z. B. 'RAM = Whiteboard')",
                          "scanner": "Prüfer (z. B. 'Virenscanner')"}, "modes": ["hide", "detect"]},
    "mail": {"wofuer": "Täuschung per Nachricht: Phishing, AiTM, Social Engineering, Spoofing",
             "felder": {"sender": "angeblicher Absender", "bait": "Köder (z. B. 'Passwort abgelaufen')", "target": "Empfänger"},
             "modes": ["phish", "blocked"]},
    "conveyor": {"wofuer": "Lieferkette: Supply-Chain-Angriffe, vergiftete Updates, Abhängigkeiten, Pakete",
                 "felder": {"source": "Hersteller", "step": "Zwischenstation (z. B. 'Update-Server')", "target": "Kunden"},
                 "modes": ["poisoned", "checked"]},
    "layers": {"wofuer": "Schichten/Zonen: Segmentierung, Defense in Depth, Zero Trust, IEC 62443 Zonen, Edge-Geräte",
               "felder": {"rings": "Liste mit 3–4 Schichten von außen nach innen (z. B. ['Internet','Firewall','Büro-Netz','Steuerung'])"},
               "modes": ["stopped", "inside"]},
}


def _txt(x, y, s, size=34, col="#ffffff", anchor="middle", op=1.0, weight=800, maxw=330):
    from .render import _text_w
    while _text_w(s, size) > maxw and size > 20:
        size -= 2
    return (f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-family="{FONT}" font-weight="{weight}" '
            f'font-size="{size}" fill="{col}" opacity="{op:.2f}">{escape(s)}</text>')


def _rv(sc, age, i):
    rv = sc.get("_reveal") or []
    t = rv[i] if i < len(rv) else 0.2 + i * 0.6
    return min(1.0, max(0.0, (age - t) / 0.3))


def _q(sc, age, dur):
    rv = sc.get("_reveal") or []
    t0 = (rv[0] if rv else 0.3) + 0.2
    return min(1.0, max(0.0, (age - t0) / max(1.2, dur - t0 - 0.6)))


def _hood(x, y, k=1.0):
    from .render import _person
    return _person(x, y, RED, hood=True, k=k)


def memory(sc, age, dur, p, accent):
    a = sc.get("analogy") or {}
    mode, q = a.get("mode", "hide"), _q(sc, age, dur)
    o = []
    # Notizbuch (Festplatte) links, Whiteboard (RAM) rechts
    o.append(f'<rect x="90" y="760" width="360" height="300" rx="16" fill="#f2efe4" stroke="{accent}" stroke-width="4"/>'
             f'<line x1="150" y1="760" x2="150" y2="1060" stroke="#d98c8c" stroke-width="3"/>'
             + "".join(f'<line x1="160" y1="{y}" x2="420" y2="{y}" stroke="#c9c3b2" stroke-width="3"/>' for y in range(810, 1050, 40)))
    # Whiteboard endet bei x=960, damit der Angreifer daneben steht und die Tafel nicht verdeckt (Redaktion 02.01.2027)
    o.append(f'<rect x="560" y="730" width="400" height="330" rx="12" fill="#ffffff" stroke="{accent}" stroke-width="4"/>'
             f'<rect x="575" y="1060" width="370" height="16" rx="6" fill="#8aa0b6"/>')
    o.append(_txt(270, 730, a.get("disk", "Festplatte"), op=_rv(sc, age, 0)))
    o.append(_txt(760, 700, a.get("ram", "Arbeitsspeicher"), op=_rv(sc, age, 1)))
    # Angreifer schreibt Code aufs Whiteboard
    w = min(1.0, q / 0.45)
    for i, ln in enumerate((0.9, 0.7, 0.8, 0.55)):
        L = 330 * ln * max(0.0, min(1.0, w * 4 - i))
        if L > 0:
            o.append(f'<line x1="600" y1="{790 + i * 60}" x2="{600 + L:.0f}" y2="{790 + i * 60}" stroke="{RED}" '
                     f'stroke-width="12" stroke-linecap="round" opacity="0.85"/>')
    o.append(_hood(1030 - 20 * w, 1110, k=min(1.0, q * 6)))  # Kapuze (±26 px) bleibt ≥ 24 px neben der Tafel
    # Prüfer (Lupe) schaut aufs Notizbuch
    s = q > 0.5
    lx = 270 + 30 * math.sin(age * 2.5) if s else 270
    if s:
        o.append(f'<g opacity="{min(1, (q - 0.5) / 0.1):.2f}"><circle cx="{lx:.0f}" cy="900" r="62" fill="none" '
                 f'stroke="{MUTE}" stroke-width="12"/><line x1="{lx+44:.0f}" y1="944" x2="{lx+96:.0f}" y2="996" '
                 f'stroke="{MUTE}" stroke-width="16" stroke-linecap="round"/></g>')
        o.append(_txt(270, 1110, a.get("scanner", "Virenscanner"), size=30, col=MUTE, op=_rv(sc, age, 2)))
    if mode == "hide" and q > 0.72:
        k = min(1, (q - 0.72) / 0.1)
        o.append(f'<g opacity="{k:.2f}"><circle cx="390" cy="800" r="30" fill="{GRN}"/><path d="M376 800 L387 812 L406 788" '
                 f'stroke="#fff" stroke-width="7" fill="none" stroke-linecap="round"/></g>')
        o.append(_txt(760, 1120, _state(sc, "unentdeckt"), size=32, col=RED, op=k))
    if mode == "detect" and q > 0.72:
        k = min(1, (q - 0.72) / 0.1)
        o.append(f'<g opacity="{k:.2f}"><ellipse cx="780" cy="895" rx="210" ry="120" fill="none" stroke="{GRN}" '
                 f'stroke-width="8" stroke-dasharray="18 10"/></g>')
        o.append(_txt(760, 1120, _state(sc, "erkannt"), size=34, col=GRN, op=k))
    return "".join(o)


def mail(sc, age, dur, p, accent):
    a = sc.get("analogy") or {}
    mode, q = a.get("mode", "phish"), _q(sc, age, dur)
    o = []
    # Empfänger rechts (Person am Schreibtisch)
    from .render import _person
    o.append(f'<rect x="760" y="960" width="250" height="20" rx="6" fill="#2c4a66"/>' + _person(885, 960, GRN))
    o.append(_txt(885, 1040, a.get("target", "Empfänger"), col=GRN, op=_rv(sc, age, 2)))
    # Absender links mit Maske
    o.append(_hood(170, 960, k=1.0))
    o.append(_txt(170, 1040, a.get("sender", "Absender"), col=RED, op=_rv(sc, age, 0)))
    # Umschlag fliegt
    x = 260 + 420 * min(1.0, q / 0.6)
    y = 820 - 90 * math.sin(min(1.0, q / 0.6) * math.pi)
    if mode == "blocked" and q > 0.45:
        x = 260 + 420 * 0.75
    o.append(f'<g transform="translate({x:.0f},{y:.0f})"><rect x="-90" y="-60" width="180" height="120" rx="10" '
             f'fill="#ffffff" stroke="{accent}" stroke-width="4"/><path d="M-90 -60 L0 10 L90 -60" fill="none" '
             f'stroke="{accent}" stroke-width="4"/><path d="M0 60 L0 110 Q0 140 -26 130" stroke="{RED}" stroke-width="7" '
             f'fill="none" opacity="{min(1, q * 3):.2f}"/></g>')
    o.append(_txt(x, y - 90, a.get("bait", "Dringend!"), size=30, col="#ffd54f", op=_rv(sc, age, 1), maxw=360))
    if mode == "blocked" and q > 0.45:
        k = min(1, (q - 0.45) / 0.1)
        o.append(f'<g opacity="{k:.2f}"><rect x="625" y="700" width="20" height="260" rx="8" fill="{GRN}"/>'
                 f'<circle cx="{x:.0f}" cy="{y - 150:.0f}" r="34" fill="{GRN}"/><path d="M{x-14:.0f} {y-150:.0f} L{x-3:.0f} {y-138:.0f} '
                 f'L{x+18:.0f} {y-164:.0f}" stroke="#fff" stroke-width="7" fill="none" stroke-linecap="round"/></g>')
    elif q > 0.65:
        k = min(1, (q - 0.65) / 0.1)
        o.append(f'<circle cx="885" cy="790" r="34" fill="{RED}" opacity="{k:.2f}"/>'
                 + _txt(885, 803, "!", size=44, op=k))
    return "".join(o)


def conveyor(sc, age, dur, p, accent):
    a = sc.get("analogy") or {}
    mode, q = a.get("mode", "poisoned"), _q(sc, age, dur)
    o = [f'<rect x="80" y="960" width="920" height="26" rx="13" fill="#2c4a66"/>']
    for i in range(10):
        cx = 110 + ((i * 100 + age * 120) % 920)
        o.append(f'<circle cx="{cx:.0f}" cy="973" r="9" fill="#1d3550"/>')
    # Stationen
    for x, key, i in ((150, "source", 0), (540, "step", 1), (900, "target", 2)):
        o.append(f'<rect x="{x-80}" y="760" width="160" height="150" rx="14" fill="{INK}" stroke="{accent}" stroke-width="4"/>')
        o.append(_txt(x, 1040, a.get(key, ""), size=30, op=_rv(sc, age, i), maxw=260))
    # Pakete laufen; das rote ist vergiftet
    for j in range(4):
        t = (q * 1.4 - j * 0.22)
        if 0 < t < 1:
            x = 150 + 750 * t
            bad = j == 1
            if mode == "checked" and bad and x > 520:
                x = 520
                o.append(f'<circle cx="540" cy="860" r="34" fill="{RED}"/>' + _txt(540, 873, "✕", size=40))
            col = RED if bad else "#ffd54f"
            o.append(f'<rect x="{x-35:.0f}" y="890" width="70" height="66" rx="8" fill="{col}" stroke="#0a1522" stroke-width="3"/>')
    if mode == "poisoned" and q > 0.75:
        k = min(1, (q - 0.75) / 0.1)
        for dx in (-50, 0, 50):
            o.append(f'<circle cx="{900+dx}" cy="720" r="16" fill="{RED}" opacity="{k:.2f}"/>')
    return "".join(o)


def layers(sc, age, dur, p, accent):
    a = sc.get("analogy") or {}
    rings = [str(r)[:22] for r in (a.get("rings") or ["Außen", "Mitte", "Innen"])][:4]
    mode, q = a.get("mode", "stopped"), _q(sc, age, dur)
    o, n = [], len(rings)
    cx, cy = 540, 900
    for i, name in enumerate(rings):
        r = 250 - i * (190 / max(1, n - 1)) if n > 1 else 200
        col = accent if i < n - 1 else GRN
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r:.0f}" fill="{INK if i == 0 else "#122a42"}" stroke="{col}" '
                 f'stroke-width="5" opacity="{0.4 + 0.6 * _rv(sc, age, min(i, 2)):.2f}"/>')
        o.append(_txt(cx, cy - r + 36, name, size=28, col=MUTE if i < n - 1 else "#ffffff", maxw=2 * r - 40))
    # Angreifer läuft von links nach innen
    stop = 1 if mode == "stopped" else n
    reach = 250 - (stop - 1) * (190 / max(1, n - 1)) if mode == "stopped" else 30
    x = 40 + (cx - reach - 40 - 40) * min(1.0, q / 0.7)
    o.append(_hood(x, cy + 70))
    if mode == "stopped" and q > 0.7:
        k = min(1, (q - 0.7) / 0.1)
        o.append(f'<circle cx="{x+40:.0f}" cy="{cy-110}" r="30" fill="{RED}" opacity="{k:.2f}"/>' + _txt(x + 40, cy - 98, "✕", 36, op=k))
    return "".join(o)


RENDER = {"memory": memory, "mail": mail, "conveyor": conveyor, "layers": layers}

# Unterkante der Analogie-Grafik inkl. Beschriftungen (Textgrundlinie + Unterlänge), ohne Einblend-Versatz und Zoom.
# Redaktion 02.01.2027 („Problem mit dem überdeckten Bild“): Bitey wurde zum Schutz des Untertitels nach oben
# geschoben und stand mit den Antennen in „Strom-Check“/„unentdeckt“ → render.py passt Bitey unter diese Kante ein.
PANEL_BOTTOM = {"doors": 1062, "memory": 1130, "mail": 1050, "conveyor": 1050, "layers": 1152}


def panel_bottom(a: dict | None) -> float:
    return PANEL_BOTTOM.get((a or {}).get("type"), 1130)


def label_keys(a: dict) -> list[str]:
    t = a.get("type")
    if t == "layers":
        return [str(x) for x in (a.get("rings") or [])][:3]
    return [str(a.get(k, "")) for k in CATALOG.get(t, {}).get("felder", {})][:3]


# Feste Zustandswörter der Grafiken je Sprache (Redaktion 02.01.2027: im englischen Video stand „unentdeckt“)
STATE_WORDS = {"en": {"unentdeckt": "undetected", "erkannt": "detected"}}


def _state(sc, word: str) -> str:
    return STATE_WORDS.get(sc.get("_lang", "de"), {}).get(word, word)


def panel(sc, age, dur, p, accent, lang: str = "de") -> str:
    sc = {**sc, "_lang": lang}
    a = sc.get("analogy") or {}
    fn = RENDER.get(a.get("type"))
    if not fn:
        return ""
    return f'<g opacity="{p:.2f}" transform="translate(0,{(1 - p) * 40:.1f})">{fn(sc, age, dur, p, accent)}</g>'


# ------------------------------------------------------------ Hintergrund-Motive (dezent, pro Thema)
MOTIFS = {
    "chip": '<rect x="-22" y="-22" width="44" height="44" rx="6"/><path d="M-30 -10H-22M-30 10H-22M22 -10H30M22 10H30M-10 -30V-22M10 -30V-22M-10 22V30M10 22V30"/>',
    "mail": '<rect x="-28" y="-18" width="56" height="36" rx="4"/><path d="M-28 -18L0 4L28 -18"/>',
    "lock": '<rect x="-20" y="-4" width="40" height="30" rx="5"/><path d="M-12 -4V-14A12 12 0 0 1 12 -14V-4"/>',
    "gear": '<circle r="14"/><path d="M0 -26V-18M0 18V26M-26 0H-18M18 0H26M-18 -18L-12 -12M12 12L18 18M18 -18L12 -12M-12 12L-18 18"/>',
    "box": '<rect x="-24" y="-20" width="48" height="40" rx="3"/><path d="M-24 -6H24M0 -20V20"/>',
    "shield": '<path d="M0 -26L22 -16V4Q22 20 0 28Q-22 20 -22 4V-16Z"/>',
    "key": '<circle cx="-12" r="12"/><path d="M0 0H28M20 0V10M28 0V8"/>',
    "wifi": '<path d="M-26 -6A36 36 0 0 1 26 -6M-16 4A22 22 0 0 1 16 4"/><circle cy="14" r="4"/>',
}


def motif_layer(name: str | None, t: float) -> str:
    shape = MOTIFS.get(name or "")
    if not shape:
        return ""
    out = []
    for i in range(14):
        x = (i * 263 + 120) % 1080
        y = (i * 397 + 300 - t * (18 + (i % 3) * 6)) % 1920
        rot = (t * (8 + i % 4 * 3) + i * 40) % 360
        out.append(f'<g transform="translate({x},{y:.0f}) rotate({rot:.0f}) scale({1.2 + (i % 3) * 0.5})">{shape}</g>')
    return f'<g fill="none" stroke="#4fc3f7" stroke-width="3" opacity="0.10">{"".join(out)}</g>'
