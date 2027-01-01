"""Szenenbild-Agent: wählt jeden Tag passende bildliche Analogien und ein Hintergrund-Motiv zum Thema.

Vermeidet Bild-Typen, die in den letzten Tagen schon liefen (Abwechslung), ändert keinen gesprochenen Text."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from . import llm
from .scenes import CATALOG, MOTIFS

STATE = Path(__file__).resolve().parent.parent / "state"


def recent(days: int = 3, today: str | None = None) -> list[str]:
    """Bild-Typen und Motive der Erklärvideos der letzten Tage (nur freigegebene bzw. letzte Version)."""
    used = []
    t = date.fromisoformat(today) if today and today[:4].isdigit() else date.today()
    for i in range(1, days + 1):
        d = STATE / (t - timedelta(days=i)).isoformat()
        files = sorted(d.glob("explain_script_v*.json"), key=lambda f: int(f.stem.split("_v")[-1])) if d.exists() else []
        if not files:
            continue
        de = json.loads(files[-1].read_text()).get("de", {})
        for sc in de.get("scenes", []):
            if sc.get("visual") == "doors":
                used.append("doors")
            elif sc.get("visual") == "analogy":
                used.append((sc.get("analogy") or {}).get("type", ""))
        if de.get("bg_motif"):
            used.append("motif:" + de["bg_motif"])
    return [u for u in dict.fromkeys(used) if u]


def direct(script: dict, topic: dict, day: str, log=print) -> list[str]:
    """Setzt in place 1–2 Analogie-Szenen + Hintergrund-Motiv. Gibt Änderungsnotizen zurück."""
    used = recent(today=day)
    scenes = script.get("scenes", [])
    listing = [{"i": i, "visual": sc.get("visual"), "text": sc.get("text")} for i, sc in enumerate(scenes)]
    prompt = f"""Du bist der Szenenbild-Agent (Art Director) des Erklärvideo-Kanals "Bitey erklärt" (Roboter-Käfer, dunkles
Tech-Design). Thema heute: {topic.get('title_de')} – {topic.get('angle', '')}
Wähle für 1–2 Szenen je eine VERSCHIEDENE eine animierte BILDLICHE ANALOGIE, die genau dieses Thema für Laien sichtbar macht, und ein dezentes
Hintergrund-Motiv. Verfügbare Analogien: {json.dumps(CATALOG, ensure_ascii=False)}
Hintergrund-Motive: {list(MOTIFS)}
In den letzten Tagen schon benutzt (NICHT wiederholen, außer es gibt wirklich keine passende Alternative): {used}
Regeln: Zielgruppe hat KEIN IT-Wissen. Die Grafik muss ohne Erklärung verständlich sein und das zeigen, was in der
Szene gesagt wird (gleicher Vergleich wie im Text, keine zweite Metapher). Beschriftungen in Alltagswörtern, nie
Theater/Film/Bühne/Drehbuch. Passt keine Analogie wirklich, wähle weniger oder keine. Die Analogie muss zur gesprochenen Szene passen (die Beschriftungen sollen Wörter aus dem Szenentext aufgreifen,
max. 24 Zeichen). Nicht Szene 0 (Hook) und nicht die letzte Szene. Mindestens eine "flow"-Szene muss bleiben.
Ersetze bevorzugt Szenen mit visual "mascot" oder "doors". Szenen mit einer Liste ("list", "mitigations" oder
Einträgen in "items") NIE ersetzen: die gesprochenen Tipps müssen groß lesbar bleiben. Steht "doors" in der Liste der letzten Tage,
MUSS jede Szene mit visual "doors" ersetzt werden. Text NICHT ändern.
SZENEN: {json.dumps(listing, ensure_ascii=False)}
Antworte als JSON: {{"bg_motif": "...", "picks": [{{"i": 2, "analogy": {{"type": "...", "mode": "...", "<feld>": "..."}},
"warum": "1 Satz"}}]}}"""
    try:
        data, _ = llm.generate_json(prompt)
    except Exception as e:  # noqa: BLE001
        log(f"Szenenbild-Agent nicht erreichbar: {llm.redact(str(e))[:120]}")
        return []
    notes = []
    flows = sum(1 for sc in scenes if sc.get("visual") == "flow")
    for pk in (data.get("picks") or [])[:3]:
        i, a = pk.get("i"), pk.get("analogy") or {}
        if not isinstance(i, int) or not 0 < i < len(scenes) - 1 or a.get("type") not in CATALOG:
            continue
        if scenes[i].get("visual") == "flow" and flows <= 1:
            continue
        if scenes[i].get("visual") in ("list", "mitigations") or len(scenes[i].get("items") or []) >= 2:
            # 31.12.: die 3 Schutz-Maßnahmen wurden zur Fließband-Grafik – 3 leere Kästen, Mini-Beschriftung (~24 px
            # statt ≥ 50 px), die Tipps standen nirgends lesbar. Listen bleiben Listen (Maßstab: Bild = Text).
            notes.append(f"Szene {i + 1}: Liste bleibt (keine Analogie über gesprochene Tipps)")
            continue
        if a["type"] in {(sc.get("analogy") or {}).get("type") for sc in scenes if sc.get("visual") == "analogy"}:
            continue  # pro Video jede Analogie höchstens einmal
        spec = CATALOG[a["type"]]
        clean = {"type": a["type"], "mode": a.get("mode") if a.get("mode") in spec["modes"] else spec["modes"][0]}
        for k in spec["felder"]:
            v = a.get(k)
            clean[k] = [str(x)[:22] for x in v][:4] if isinstance(v, list) else str(v or "")[:24]
        if scenes[i].get("visual") == "flow":
            flows -= 1
        scenes[i]["visual"] = "analogy"
        scenes[i]["analogy"] = clean
        scenes[i].pop("doors", None)  # alte Tür-Beschriftungen nicht mitschleppen
        notes.append(f"Szene {i + 1}: {a['type']} ({clean['mode']}) – {pk.get('warum', '')}")
    if "doors" in used:  # Tür-Grafik lief kürzlich: übrig gebliebene Tür-Szenen bekommen eine Liste/Maskottchen
        for j, sc in enumerate(scenes):
            if sc.get("visual") == "doors":
                sc["visual"] = "mascot"
                sc.pop("doors", None)
                notes.append(f"Szene {j + 1}: Tür-Grafik entfernt (lief kürzlich)")
    if data.get("bg_motif") in MOTIFS:
        script["bg_motif"] = data["bg_motif"]
        notes.append(f"Hintergrund-Motiv: {data['bg_motif']}")
    log("Szenenbild: " + ("; ".join(notes) or "keine Änderung"))
    return notes
