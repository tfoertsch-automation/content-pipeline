"""KEV, der Robo-Bug, als SVG-Baustein (aus dem Charakterbogen abgeleitet)."""
from __future__ import annotations

from xml.sax.saxutils import escape

G, R, A = "#39ff88", "#ff4d4d", "#ffb020"

DEFS = """<linearGradient id="metal" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#c9d3dd"/><stop offset="1" stop-color="#7f8d9b"/></linearGradient>"""


def _eyes(expr: str, blink: bool) -> str:
    if blink:
        return (f'<rect x="160" y="218" width="26" height="4" rx="2" fill="{G}"/>'
                f'<rect x="214" y="218" width="26" height="4" rx="2" fill="{G}"/>')
    return {
        "neutral": f'<rect x="160" y="212" width="26" height="16" rx="4" fill="{G}"/>'
                   f'<rect x="214" y="212" width="26" height="16" rx="4" fill="{G}"/>',
        "alarm": f'<rect x="158" y="206" width="30" height="28" rx="6" fill="{R}"/>'
                 f'<rect x="212" y="206" width="30" height="28" rx="6" fill="{R}"/>'
                 f'<rect x="168" y="214" width="10" height="12" fill="#2a0606"/>'
                 f'<rect x="222" y="214" width="10" height="12" fill="#2a0606"/>',
        "relief": f'<path d="M160 228 Q173 208 186 228" fill="none" stroke="{G}" stroke-width="7" stroke-linecap="round"/>'
                  f'<path d="M214 228 Q227 208 240 228" fill="none" stroke="{G}" stroke-width="7" stroke-linecap="round"/>',
        "skeptic": f'<rect x="160" y="219" width="26" height="7" rx="3" fill="{A}"/>'
                   f'<rect x="214" y="210" width="26" height="18" rx="4" fill="{A}"/>'
                   f'<rect x="210" y="200" width="34" height="5" rx="2" fill="{A}" transform="rotate(-10 227 202)"/>',
    }.get(expr, "")


def _display(disp: str, cve: str, cvss: str, ampel: str, t: float) -> tuple[str, str]:
    mono = 'font-family="DejaVu Sans Mono, monospace" font-weight="bold"'
    if disp == "cve" and cve:
        num = cve.upper().replace("CVE-", "")
        size = 16 if len(num) <= 10 else 13
        sub = f'<text x="200" y="412" text-anchor="middle" {mono} font-size="13" fill="{R}">CVSS {escape(cvss)}</text>' if cvss else ""
        return (f'<text x="200" y="362" text-anchor="middle" {mono} font-size="22" fill="{G}">CVE</text>'
                f'<text x="200" y="388" text-anchor="middle" {mono} font-size="{size}" fill="{G}">{escape(num)}</text>{sub}', G)
    if disp == "kev":
        on = int(t * 2) % 2 == 0
        return (f'<rect x="158" y="350" width="84" height="40" rx="8" fill="none" stroke="{R}" stroke-width="4"/>'
                f'<text x="200" y="378" text-anchor="middle" {mono} font-size="22" fill="{R}">KEV</text>'
                f'<text x="200" y="408" text-anchor="middle" {mono} font-size="11" fill="{R}" opacity="{1 if on else 0.45}">EXPLOITED</text>', R)
    if disp == "alert":
        op = 0.55 + 0.45 * (int(t * 3) % 2)
        return (f'<g opacity="{op}"><path d="M200 334 L240 404 L160 404 Z" fill="none" stroke="{R}" stroke-width="6" stroke-linejoin="round"/>'
                f'<rect x="196" y="354" width="8" height="28" rx="3" fill="{R}"/><circle cx="200" cy="392" r="5" fill="{R}"/></g>', R)
    if disp == "ampel":
        lit = {"rot": 0, "gelb": 1, "gruen": 2}.get(ampel, 0)
        cols_on = ["#ff6b6b", "#ffc93c", "#3ddc84"]
        cols_off = ["#7a3434", "#b8902a", "#2f9e5c"]
        lights = ""
        for i, cy in enumerate((348, 374, 400)):
            if i == lit:
                lights += (f'<circle cx="200" cy="{cy}" r="15" fill="{cols_on[i]}" opacity="0.35"/>'
                           f'<circle cx="200" cy="{cy}" r="11" fill="{cols_on[i]}"/>')
            else:
                lights += f'<circle cx="200" cy="{cy}" r="11" fill="{cols_off[i]}"/>'
        return (f'<rect x="174" y="326" width="52" height="96" rx="16" fill="#3a4a5c" stroke="#8d9aa8" stroke-width="3"/>{lights}',
                cols_on[lit])
    if disp == "question":
        return (f'<text x="200" y="398" text-anchor="middle" {mono} font-size="60" fill="{A}">?</text>', A)
    # shield
    return (f'<path d="M200 334 L236 346 Q236 388 200 408 Q164 388 164 346 Z" fill="none" stroke="{G}" stroke-width="5"/>'
            f'<path d="M184 372 L196 384 L218 360" fill="none" stroke="{G}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>', G)


def bug(x: float, y: float, s: float = 1.0, *, expression="neutral", display="shield", cve="", cvss="",
        ampel="rot", t: float = 0.0, talk: float = 0.0, blink: bool = False, rot: float = 0.0) -> str:
    """Zeichnet KEV mit Mittelpunkt (x, y). talk = 0..1 (Lautstärke) lässt das Visier aufleuchten."""
    disp_svg, dcol = _display(display, cve, cvss, ampel, t)
    alarm = expression == "alarm"
    ant_l = R if (alarm or int(t * 1.5) % 2 == 0) else "#5a2020"
    ant_r = R if alarm else (G if int(t * 1.5 + 0.5) % 2 == 0 else "#1f5a38")
    visor = "#2a0606" if alarm else "#06140c"
    glow_col = R if alarm else (A if expression == "skeptic" else G)
    glow = f'<rect x="142" y="200" width="116" height="40" rx="20" fill="{glow_col}" opacity="{0.08 + 0.35 * talk:.3f}"/>'
    legs_wiggle = 3 * __import__("math").sin(t * 6)
    return f'''<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.2f}) scale({s}) translate(-200,-300)">
<g stroke="#8d9aa8" stroke-width="9" stroke-linecap="round" fill="none">
<path d="M118 330 L72 {312+legs_wiggle:.1f} L60 280"/><path d="M112 380 L64 {392-legs_wiggle:.1f} L50 420"/><path d="M128 430 L90 {466+legs_wiggle:.1f} L92 494"/>
<path d="M282 330 L328 {312-legs_wiggle:.1f} L340 280"/><path d="M288 380 L336 {392+legs_wiggle:.1f} L350 420"/><path d="M272 430 L310 {466-legs_wiggle:.1f} L308 494"/>
</g>
<g fill="{G}"><circle cx="72" cy="{312+legs_wiggle:.1f}" r="7"/><circle cx="64" cy="{392-legs_wiggle:.1f}" r="7"/><circle cx="90" cy="{466+legs_wiggle:.1f}" r="7"/><circle cx="328" cy="{312-legs_wiggle:.1f}" r="7"/><circle cx="336" cy="{392+legs_wiggle:.1f}" r="7"/><circle cx="310" cy="{466-legs_wiggle:.1f}" r="7"/></g>
<ellipse cx="200" cy="378" rx="104" ry="118" fill="url(#metal)"/>
<path d="M200 262 V312 M200 430 V494" stroke="#5d6b79" stroke-width="5"/>
<g fill="#5d6b79"><circle cx="128" cy="312" r="5"/><circle cx="272" cy="312" r="5"/><circle cx="118" cy="380" r="5"/><circle cx="282" cy="380" r="5"/><circle cx="132" cy="450" r="5"/><circle cx="268" cy="450" r="5"/></g>
<rect x="138" y="318" width="124" height="108" rx="14" fill="#06140c" stroke="#3a4856" stroke-width="5"/>
<ellipse cx="200" cy="372" rx="60" ry="50" fill="{dcol}" opacity="0.14"/>
{disp_svg}
<path d="M128 250 Q128 168 200 168 Q272 168 272 250 Z" fill="url(#metal)"/>
<rect x="124" y="244" width="152" height="30" rx="10" fill="#7f8d9b"/>
<text x="200" y="265" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="14" font-weight="bold" fill="#2b3642">BITEY</text>
<rect x="142" y="200" width="116" height="40" rx="20" fill="{visor}"/>
{glow}
{_eyes(expression, blink)}
<path d="M168 172 L140 118" stroke="#8d9aa8" stroke-width="6" stroke-linecap="round"/>
<path d="M232 172 L260 118" stroke="#8d9aa8" stroke-width="6" stroke-linecap="round"/>
<circle cx="138" cy="112" r="10" fill="{ant_l}"/><circle cx="262" cy="112" r="10" fill="{ant_r}"/>
</g>'''
