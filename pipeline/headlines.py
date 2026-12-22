"""Überschriften-Agent: prüft die Einblendungen oben (keyword) in DE und EN.

Jede Einblendung muss eine vollständige, kurze Überschrift sein (1–4 Wörter, max. 24 Zeichen) – nie ein Halbsatz
wie "Cisco-Firewalls im" oder "Volle Kontrolle per". Ein Aufruf für beide Sprachen."""
from __future__ import annotations

import json

from . import brand, llm


def check(de: dict, en: dict, log=print) -> list[str]:
    sd, se = de.get("scenes", []), en.get("scenes", [])
    rows = [{"i": i, "de_text": a.get("text"), "de_keyword": a.get("keyword"),
             "en_text": (se[i] if i < len(se) else {}).get("text"), "en_keyword": (se[i] if i < len(se) else {}).get("keyword")}
            for i, a in enumerate(sd)]
    from .editor import lessons
    les = lessons()
    prompt = f"""Du prüfst die Überschriften (Einblendung oben) eines Hochkant-Videos in Deutsch und Englisch.
Der Text-Redakteur hat die Sätze bereits redigiert – Überschriften müssen exakt dazu passen, nichts übertreiben
und nichts Falsches behaupten (z. B. nicht „Lokal ist sicher“, wenn der Satz „schwerer angreifbar“ sagt).
{"Lektionen des Text-Redakteurs (gelten auch für Überschriften): " + " | ".join(les[:8]) if les else ""}
Regeln für JEDE Überschrift:
- vollständige Überschrift, die allein Sinn ergibt: Nomen-Phrase ("Lücke in Cisco-Firewalls") oder kurze vollständige
  Aussage ("Angreifer übernehmen Geräte"). NIE ein abgeschnittener Satzanfang ("Cisco-Firewalls im", "Volle Kontrolle
  per", "Kritischer").
- 1–4 Wörter, max. 24 Zeichen, passt zum gesprochenen Text der Szene, für Laien verständlich.
- Szene 0 (i = 0) ist die erste Einblendung im Feed: dort ein vollständiger Mini-Satz mit Folge für den Zuschauer
  ("Dein Router ist offen", "Your router is open") statt eines bloßen Produktnamens.
- Zahlen, CVE-Nummern und Versionen exakt übernehmen. Abkürzungen nur, wenn sie im Text erklärt werden.
- Gute Überschriften unverändert lassen.
SZENEN: {json.dumps(rows, ensure_ascii=False)}
Antworte als JSON: {{"fixes": [{{"i": 0, "de": "neue DE-Überschrift oder null", "en": "neue EN-Überschrift oder null",
"warum": "kurz"}}]}}"""
    notes = []
    try:
        data, _ = llm.generate_json(prompt)
        for f in (data if isinstance(data, list) else (data.get("fixes") or [])):
            if not isinstance(f, dict):
                continue
            i = f.get("i")
            if not isinstance(i, int) or i >= len(sd):
                continue
            for lang, sc_list in (("de", sd), ("en", se)):
                new = (f.get(lang) or "").strip()
                if new and i < len(sc_list) and new != sc_list[i].get("keyword") and len(new) <= 30:
                    notes.append(f"{lang.upper()} Szene {i + 1}: „{sc_list[i].get('keyword')}“ → „{new}“")
                    sc_list[i]["keyword"] = new
    except Exception as e:  # noqa: BLE001
        log(f"Überschriften-Agent nicht erreichbar: {llm.redact(str(e))[:120]}")
    for lang, sc_list in (("de", sd), ("en", se)):  # Sicherung ohne KI
        for i, sc in enumerate(sc_list):
            safe = brand.headline_safe(sc.get("keyword", ""), lang)
            if safe != sc.get("keyword"):
                notes.append(f"{lang.upper()} Szene {i + 1}: Halbsatz-Ende entfernt → „{safe}“")
                sc["keyword"] = safe
    log("Überschriften: " + ("; ".join(notes) or "alle in Ordnung"))
    return notes
