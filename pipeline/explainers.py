"""Themen-Backlog für 'KEV erklärt' und die tägliche A/B/C-Auswahl.

A und B: die nächsten unbenutzten Themen aus dem Backlog (Reihenfolge = Priorität).
C: ein Konzept passend zur Tagesmeldung (schlägt die Recherche-KI vor).
"""
from __future__ import annotations

import json
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
USED = STATE / "explainers_used.json"

BACKLOG = [
    {"id": "cvss-epss-kev", "scholar_query": "vulnerability prioritization CVSS EPSS exploit prediction",
     "title_de": "CVSS, EPSS und KEV: Wie gefährlich ist eine Lücke wirklich?",
     "title_en": "CVSS, EPSS and KEV: how dangerous is a vulnerability really?",
     "angle": "Warum eine 9.8 nicht automatisch 'sofort' heißt und eine 7.5 manchmal schon: Schweregrad (CVSS) vs. "
              "Ausnutzungs-Wahrscheinlichkeit (EPSS) vs. belegte Ausnutzung (KEV). Praxisregel für die Patch-Reihenfolge.",
     "sources": ["https://www.first.org/cvss/v4.0/user-guide", "https://www.first.org/cvss/specification-document",
                 "https://www.first.org/epss/", "https://www.first.org/epss/model",
                 "https://www.cisa.gov/known-exploited-vulnerabilities",
                 "https://www.cisa.gov/known-exploited-vulnerabilities-catalog"]},
    {"id": "auth-bypass", "scholar_query": "authentication bypass vulnerability detection web application",
     "title_de": "Authentication Bypass erklärt: Rein ohne Passwort",
     "title_en": "Authentication bypass explained: getting in without a password",
     "angle": "Was ein Authentication Bypass ist (CWE-287), typische Ursachen (fehlende Prüfung, alternative Pfade, "
              "Logikfehler), warum Admin-Oberflächen im Internet so gefährlich sind; Beispiel: aktuelle Fortinet-Lücke.",
     "cves": ["CVE-2026-147577"],
     "sources": ["https://cwe.mitre.org/data/definitions/287.html", "https://cwe.mitre.org/data/definitions/288.html",
                 "https://owasp.org/Top10/A07_2021-Identification_and_Authentication_Failures/",
                 "https://cveawg.mitre.org/api/cve/CVE-2026-147577"]},
    {"id": "zero-day-lifecycle", "scholar_query": "zero-day vulnerability exploitation time to exploit",
     "title_de": "Vom Zero-Day zum Massenangriff",
     "title_en": "From zero-day to mass exploitation",
     "angle": "Lebenszyklus einer Lücke: Entdeckung, Meldung/CVE, Patch, Proof of Concept, Massenscans, KEV-Eintrag. "
              "Warum das Zeitfenster zwischen Patch und Angriff immer kürzer wird.",
     "sources": ["https://www.cve.org/About/Process", "https://www.cisa.gov/known-exploited-vulnerabilities",
                 "https://www.first.org/epss/", "https://cwe.mitre.org/about/index.html"]},
    {"id": "edge-devices", "scholar_query": "VPN firewall edge device vulnerability exploitation",
     "title_de": "Warum Firewalls und VPNs ständig das Einfallstor sind",
     "title_en": "Why firewalls and VPNs keep being the way in",
     "angle": "Edge-Geräte (VPN, Firewall, Gateways) sind aus dem Internet erreichbar, laufen ohne EDR, haben hohe "
              "Rechte und werden selten gepatcht. Was Admins konkret tun sollten.",
     "sources": ["https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
                 "https://www.ncsc.gov.uk/collection/device-security-guidance",
                 "https://www.bsi.bund.de/DE/Themen/Unternehmen-und-Organisationen/Informationen-und-Empfehlungen/Empfehlungen-nach-Angriffszielen/Netzwerk/netzwerk_node.html"]},
    {"id": "ransomware-chain", "scholar_query": "ransomware attack lifecycle kill chain",
     "title_de": "Anatomie eines Ransomware-Angriffs",
     "title_en": "Anatomy of a ransomware attack",
     "angle": "Die Kette: Erstzugriff, Rechteausweitung, Ausbreitung im Netz, Datenabfluss, Verschlüsselung, Erpressung "
              "– und an welcher Stelle man sie am besten unterbricht.",
     "sources": ["https://www.cisa.gov/stopransomware/ransomware-guide", "https://attack.mitre.org/tactics/enterprise/",
                 "https://www.bsi.bund.de/DE/Themen/Unternehmen-und-Organisationen/Cyber-Sicherheitslage/Analysen-und-Prognosen/Ransomware-Angriffe/ransomware-angriffe_node.html"]},
    {"id": "aitm-mfa", "scholar_query": "adversary-in-the-middle phishing MFA bypass session token",
     "title_de": "Phishing, das MFA aushebelt (Adversary-in-the-Middle)",
     "title_en": "Phishing that beats MFA (adversary-in-the-middle)",
     "angle": "Wie AiTM-Phishing Session-Cookies stiehlt und damit MFA umgeht; warum FIDO2/Passkeys dagegen helfen.",
     "sources": ["https://attack.mitre.org/techniques/T1557/", "https://attack.mitre.org/techniques/T1539/",
                 "https://fidoalliance.org/passkeys/"]},
    {"id": "supply-chain", "scholar_query": "software supply chain attack open source package",
     "title_de": "Supply-Chain-Angriffe: Wenn das Update der Angriff ist",
     "title_en": "Supply-chain attacks: when the update is the attack",
     "angle": "Verseuchte Pakete (npm/PyPI), kompromittierte Build-Systeme und Updates; warum ein Paket tausende Firmen "
              "trifft; Gegenmaßnahmen: Pinning, SBOM, Signaturen.",
     "sources": ["https://attack.mitre.org/techniques/T1195/", "https://slsa.dev/spec/v1.0/about",
                 "https://www.cisa.gov/sbom"]},
    {"id": "lotl", "scholar_query": "living off the land attack detection",
     "title_de": "Living off the Land: Angriffe nur mit Windows-Bordmitteln",
     "title_en": "Living off the land: attacks using only built-in tools",
     "angle": "Warum Angreifer PowerShell, WMI & Co. nutzen, wieso Virenscanner das schwer erkennen, was hilft.",
     "sources": ["https://www.cisa.gov/resources-tools/resources/identifying-and-mitigating-living-land-techniques",
                 "https://attack.mitre.org/techniques/T1059/001/", "https://lolbas-project.github.io/"]},
    {"id": "zero-trust", "scholar_query": "zero trust architecture",
     "title_de": "Zero Trust statt VPN – was es wirklich bedeutet",
     "title_en": "Zero trust instead of VPN – what it really means",
     "angle": "Kein implizites Vertrauen ins Netz, Zugriff pro Anwendung, Identität + Gerät + Kontext; Unterschied zu "
              "klassischem VPN; typische Missverständnisse.",
     "sources": ["https://csrc.nist.gov/pubs/sp/800/207/final", "https://www.cisa.gov/zero-trust-maturity-model"]},
    {"id": "iec62443-zones", "scholar_query": "IEC 62443 zones conduits industrial control system security",
     "title_de": "OT-Security: Zonen und Conduits nach IEC 62443",
     "title_en": "OT security: zones and conduits (IEC 62443)",
     "angle": "Warum Industrienetze in Zonen mit Sicherheitsstufen aufgeteilt werden und Verbindungen (Conduits) "
              "kontrolliert sein müssen; einfaches Beispiel Büro → Leitstand → Steuerung.",
     "sources": ["https://www.isa.org/standards-and-publications/isa-standards/isa-iec-62443-series-of-standards",
                 "https://www.cisa.gov/topics/industrial-control-systems",
                 "https://www.bsi.bund.de/DE/Themen/Unternehmen-und-Organisationen/Informationen-und-Empfehlungen/ICS/ics_node.html"]},
    {"id": "ot-patching", "scholar_query": "industrial control system patch management",
     "title_de": "Warum Patchen in Fabriken so schwer ist",
     "title_en": "Why patching in factories is so hard",
     "angle": "Verfügbarkeit vor Vertraulichkeit, Wartungsfenster, Herstellerfreigaben, Altsysteme; was man stattdessen "
              "tut: Segmentierung, Fernzugriff absichern, Monitoring.",
     "sources": ["https://www.cisa.gov/topics/industrial-control-systems", "https://csrc.nist.gov/pubs/sp/800/82/r3/final"]},
    {"id": "pqc", "scholar_query": "post-quantum cryptography migration",
     "title_de": "Post-Quanten-Kryptografie: Warum jetzt umstellen?",
     "title_en": "Post-quantum cryptography: why switch now?",
     "angle": "'Harvest now, decrypt later', neue NIST-Standards (ML-KEM, ML-DSA), Fristen der Behörden, was Firmen jetzt "
              "inventarisieren sollten.",
     "sources": ["https://csrc.nist.gov/projects/post-quantum-cryptography",
                 "https://www.nist.gov/news-events/news/2024/08/nist-releases-first-3-finalized-post-quantum-encryption-standards"]},
]


def used_ids() -> list[str]:
    return json.loads(USED.read_text()) if USED.exists() else []


def mark_used(topic_id: str) -> None:
    import os
    if os.environ.get("MAIL_DRY_RUN") == "1":  # Testläufe verbrauchen keine Themen
        return
    ids = used_ids()
    if topic_id and topic_id not in ids:
        ids.append(topic_id)
        USED.parent.mkdir(parents=True, exist_ok=True)
        USED.write_text(json.dumps(ids, ensure_ascii=False, indent=1))


def next_backlog(n: int = 2) -> list[dict]:
    used = set(used_ids())
    free = [t for t in BACKLOG if t["id"] not in used]
    if len(free) < n:  # Backlog durch -> von vorn (Wiederholung mit neuem Blickwinkel ist ok)
        free = BACKLOG[:]
    return [dict(t) for t in free[:n]]


def options(concept_of_day: dict | None) -> list[dict]:
    opts = next_backlog(2)
    if concept_of_day and concept_of_day.get("title_de"):
        c = dict(concept_of_day)
        c.setdefault("id", "tagesbezug")
        c.setdefault("sources", [])
        opts.append(c)
    for letter, o in zip("ABC", opts):
        o["letter"] = letter
    return opts


def default_letter() -> str:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    f = STATE / "explainer_default.json"
    if f.exists():
        d = json.loads(f.read_text())
        if d.get("date") == datetime.now(timezone.utc).astimezone(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d"):
            return d.get("letter", "A")
    return "A"
