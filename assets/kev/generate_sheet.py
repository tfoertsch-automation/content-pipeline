G="#39ff88"; R="#ff4d4d"; A="#ffb020"
def bug(x,y,s=1.0,eyes="neutral",disp="shield",ant=("#ff4d4d",G),tint="#06140c"):
    E={
     "neutral":f'<rect x="160" y="212" width="26" height="16" rx="4" fill="{G}"/><rect x="214" y="212" width="26" height="16" rx="4" fill="{G}"/>',
     "alarm":f'<rect x="158" y="206" width="30" height="28" rx="6" fill="{R}"/><rect x="212" y="206" width="30" height="28" rx="6" fill="{R}"/><rect x="168" y="214" width="10" height="12" fill="#2a0606"/><rect x="222" y="214" width="10" height="12" fill="#2a0606"/>',
     "relief":f'<path d="M160 228 Q173 208 186 228" fill="none" stroke="{G}" stroke-width="7" stroke-linecap="round"/><path d="M214 228 Q227 208 240 228" fill="none" stroke="{G}" stroke-width="7" stroke-linecap="round"/>',
     "skeptic":f'<rect x="160" y="219" width="26" height="7" rx="3" fill="{A}"/><rect x="214" y="210" width="26" height="18" rx="4" fill="{A}"/><rect x="210" y="200" width="34" height="5" rx="2" fill="{A}" transform="rotate(-10 227 202)"/>',
    }[eyes]
    D={
     "shield":f'<path d="M200 334 L236 346 Q236 388 200 408 Q164 388 164 346 Z" fill="none" stroke="{G}" stroke-width="5"/><path d="M184 372 L196 384 L218 360" fill="none" stroke="{G}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>',
     "alert":f'<path d="M200 334 L240 404 L160 404 Z" fill="none" stroke="{R}" stroke-width="6" stroke-linejoin="round"/><rect x="196" y="354" width="8" height="28" rx="3" fill="{R}"/><circle cx="200" cy="392" r="5" fill="{R}"/>',
     "ampel":f'<rect x="174" y="326" width="52" height="96" rx="16" fill="#3a4a5c" stroke="#8d9aa8" stroke-width="3"/><circle cx="200" cy="348" r="15" fill="{R}" opacity="0.35"/><circle cx="200" cy="348" r="11" fill="#ff6b6b"/><circle cx="196" cy="344" r="3.5" fill="#ffd6d6"/><circle cx="200" cy="374" r="11" fill="#b8902a"/><circle cx="200" cy="400" r="11" fill="#2f9e5c"/>',
     "cve":f'<text x="200" y="364" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="20" font-weight="bold" fill="{G}">CVE</text><text x="200" y="390" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="15" fill="{G}">2026-1337</text><text x="200" y="412" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="13" fill="{R}">CVSS 9.8</text>',
     "kev":f'<rect x="158" y="350" width="84" height="40" rx="8" fill="none" stroke="{R}" stroke-width="4"/><text x="200" y="378" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="22" font-weight="bold" fill="{R}">KEV</text><text x="200" y="408" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="11" fill="{R}">EXPLOITED</text>',
     "question":f'<text x="200" y="398" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="60" font-weight="bold" fill="{A}">?</text>',
    }[disp]
    dispcol={"alert":R,"kev":R,"question":A,"ampel":R}.get(disp,G)
    return f'''<g transform="translate({x},{y}) scale({s}) translate(-200,-300)">
    <g stroke="#8d9aa8" stroke-width="9" stroke-linecap="round" fill="none">
      <path d="M118 330 L72 312 L60 280"/><path d="M112 380 L64 392 L50 420"/><path d="M128 430 L90 466 L92 494"/>
      <path d="M282 330 L328 312 L340 280"/><path d="M288 380 L336 392 L350 420"/><path d="M272 430 L310 466 L308 494"/>
    </g>
    <g fill="{G}"><circle cx="72" cy="312" r="7"/><circle cx="64" cy="392" r="7"/><circle cx="90" cy="466" r="7"/><circle cx="328" cy="312" r="7"/><circle cx="336" cy="392" r="7"/><circle cx="310" cy="466" r="7"/></g>
    <ellipse cx="200" cy="378" rx="104" ry="118" fill="url(#metal)"/>
    <path d="M200 262 V312 M200 430 V494" stroke="#5d6b79" stroke-width="5"/>
    <g fill="#5d6b79"><circle cx="128" cy="312" r="5"/><circle cx="272" cy="312" r="5"/><circle cx="118" cy="380" r="5"/><circle cx="282" cy="380" r="5"/><circle cx="132" cy="450" r="5"/><circle cx="268" cy="450" r="5"/></g>
    <rect x="138" y="318" width="124" height="108" rx="14" fill="#06140c" stroke="#3a4856" stroke-width="5"/>
    <ellipse cx="200" cy="372" rx="60" ry="50" fill="{dispcol}" opacity="0.12"/>
    {D}
    <path d="M128 250 Q128 168 200 168 Q272 168 272 250 Z" fill="url(#metal)"/>
    <rect x="124" y="244" width="152" height="30" rx="10" fill="#7f8d9b"/>
    <text x="200" y="265" text-anchor="middle" font-family="DejaVu Sans Mono, monospace" font-size="14" font-weight="bold" fill="#2b3642">KEV</text>
    <rect x="142" y="200" width="116" height="40" rx="20" fill="{tint}"/>
    {E}
    <path d="M168 172 L140 118" stroke="#8d9aa8" stroke-width="6" stroke-linecap="round"/>
    <path d="M232 172 L260 118" stroke="#8d9aa8" stroke-width="6" stroke-linecap="round"/>
    <circle cx="138" cy="112" r="10" fill="{ant[0]}"/><circle cx="262" cy="112" r="10" fill="{ant[1]}"/>
  </g>'''
W,H=1600,980
o=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="DejaVu Sans, Arial, sans-serif">',
'''<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d1b2a"/><stop offset="1" stop-color="#14263b"/></linearGradient>
<linearGradient id="metal" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c9d3dd"/><stop offset="1" stop-color="#7f8d9b"/></linearGradient></defs>''',
f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
'<text x="60" y="78" font-size="44" font-weight="bold" fill="#e8eef4">KEV <tspan fill="#39ff88">·</tspan> der Robo-Bug</text>',
'<text x="60" y="114" font-size="20" fill="#9fb3c8">Charakterbogen v1 · Security-News DE/EN · Name nach CISAs „Known Exploited Vulnerabilities“</text>',
# hero
'<rect x="40" y="140" width="460" height="560" rx="22" fill="#0f2236" stroke="#24415f" stroke-width="2"/>',
bug(270,430,1.0,"neutral","shield"),
'<text x="270" y="680" text-anchor="middle" font-size="22" font-weight="bold" fill="#e8eef4">Hauptansicht</text>',
'<text x="530" y="170" font-size="24" font-weight="bold" fill="#e8eef4">Gesichtsausdrücke (Visier)</text>']
ex=[("neutral","shield",("#ff4d4d",G),"Neutral","Standard, Erklärteil"),
    ("alarm","alert",(R,R),"Alarmiert","kritisch / aktiv ausgenutzt"),
    ("relief","shield",(G,G),"Erleichtert","Patch da / Entwarnung"),
    ("skeptic","question",(A,G),"Skeptisch","Hype? Wenig Risiko")]
for i,(e,d,a,t,sub) in enumerate(ex):
    cx=530+i*265
    o.append(f'<rect x="{cx}" y="190" width="245" height="290" rx="18" fill="#0f2236" stroke="#24415f" stroke-width="2"/>')
    o.append(bug(cx+122,318,0.44,e,d,a,"#2a0606" if e=="alarm" else "#06140c"))
    o.append(f'<text x="{cx+122}" y="448" text-anchor="middle" font-size="19" font-weight="bold" fill="#e8eef4">{t}</text>')
    o.append(f'<text x="{cx+122}" y="470" text-anchor="middle" font-size="14" fill="#9fb3c8">{sub}</text>')
o.append('<text x="530" y="530" font-size="24" font-weight="bold" fill="#e8eef4">Brust-Display (wechselt je Meldung)</text>')
ds=[("shield","Schild","gepatcht / sicher"),("cve","CVE-Nummer","Bug des Tages"),("kev","KEV-Badge","aktiv ausgenutzt"),("ampel","Patch-Ampel","rot / gelb / grün")]
for i,(d,t,sub) in enumerate(ds):
    cx=530+i*265
    o.append(f'<rect x="{cx}" y="550" width="245" height="150" rx="18" fill="#0f2236" stroke="#24415f" stroke-width="2"/>')
    o.append(f'<g transform="translate({cx+122-200*0.72},{564-318*0.72}) scale(0.72)"><rect x="138" y="318" width="124" height="108" rx="14" fill="#06140c" stroke="#3a4856" stroke-width="5"/></g>')
    # reuse display content via bug() is heavy; draw display only
    import re
    b=bug(0,0,1,"neutral",d)
    disp=b.split('<rect x="138" y="318"')[1].split('<path d="M128 250')[0]
    o.append(f'<g transform="translate({cx+122-200*0.72},{564-318*0.72}) scale(0.72)"><rect x="138" y="318"'+disp+'</g>')
    o.append(f'<text x="{cx+122}" y="672" text-anchor="middle" font-size="18" font-weight="bold" fill="#e8eef4">{t}</text>')
    o.append(f'<text x="{cx+122}" y="692" text-anchor="middle" font-size="14" fill="#9fb3c8">{sub}</text>')
# palette + rules
o.append('<text x="60" y="760" font-size="24" font-weight="bold" fill="#e8eef4">Farben</text>')
pal=[("#0d1b2a","Nachtblau","Hintergrund"),("#39ff88","Terminal-Grün","sicher / Akzent"),("#ff4d4d","Alarm-Rot","kritisch"),("#ffb020","Warn-Gelb","prüfen"),("#c9d3dd","Metall","Körper")]
for i,(c,n,u) in enumerate(pal):
    x=60+i*190
    o.append(f'<rect x="{x}" y="780" width="170" height="70" rx="12" fill="{c}" stroke="#3a5068" stroke-width="2"/>')
    o.append(f'<text x="{x}" y="876" font-size="16" font-weight="bold" fill="#e8eef4">{n}</text><text x="{x}" y="896" font-size="13" fill="#9fb3c8">{c} · {u}</text>')
o.append('<text x="1030" y="760" font-size="24" font-weight="bold" fill="#e8eef4">Regeln</text>')
rules=["Figur bleibt immer gleich – nur Visier,","Antennen-LEDs und Display ändern sich","Display = Thema des Videos in 1 Blick","Rot nur bei KEV / aktiver Ausnutzung","Schriftzug „KEV“ am Kopf = Wiedererkennung","Signatur-Satz am Ende: „Patch it. – KEV“"]
for i,r in enumerate(rules):
    o.append(f'<text x="1030" y="{796+i*26}" font-size="16" fill="#cfdbe7">{"•" if i!=1 else " "} {r}</text>')
o.append('<text x="60" y="950" font-size="14" fill="#5f7891">Vektorgrafik · animierbar in Remotion (Blinzeln, Antennen-Blinken, Display-Wechsel, Bein-Wackeln)</text>')
o.append('</svg>')
open('KEV-Charakterbogen.svg','w').write("\n".join(o))
