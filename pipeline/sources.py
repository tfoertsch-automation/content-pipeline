"""Quellen abrufen und Kandidaten für das Thema des Tages bilden.

Jede Quelle ist fehlertolerant: fällt eine aus, läuft der Rest weiter und der
Ausfall wird im Status vermerkt.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import feedparser
import requests

UA = {"User-Agent": "kev-content-pipeline/1.0 (+github actions)"}
CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)

KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EPSS_URL = "https://api.first.org/data/v1/epss"
NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"

# Nachrichten- und Advisory-Feeds (Name, URL, Sprache, Gewicht)
FEEDS = [
    ("CISA Advisories", "https://www.cisa.gov/cybersecurity-advisories/all.xml", "en", 1.5),
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/", "en", 1.0),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews", "en", 1.0),
    ("SecurityWeek", "https://www.securityweek.com/feed/", "en", 1.0),
    ("heise Security", "https://www.heise.de/security/rss/news-atom.xml", "de", 1.2),
    ("BSI / CERT-Bund", "https://wid.cert-bund.de/content/public/securityAdvisory/rss", "de", 1.2),
    # Vorfälle bei Unternehmen (Datenlecks, Ransomware, Ausfälle)
    ("The Record", "https://therecord.media/feed", "en", 1.0),
    ("DataBreaches.net", "https://databreaches.net/feed/", "en", 0.8),
    ("Golem Security", "https://rss.golem.de/rss.php?tp=sec&feed=RSS2.0", "de", 1.1),
    ("Security-Insider", "https://www.security-insider.de/rss/news.xml", "de", 1.0),
]

# Hersteller/Produkte, die bei vielen Firmen im Einsatz sind -> höhere Relevanz
BIG_VENDORS = [
    "microsoft", "windows", "exchange", "sharepoint", "fortinet", "fortigate", "fortios",
    "cisco", "ivanti", "palo alto", "pan-os", "citrix", "netscaler", "vmware", "esxi",
    "apple", "ios", "chrome", "google", "android", "atlassian", "confluence", "jira",
    "oracle", "sap", "siemens", "schneider", "juniper", "sonicwall", "f5", "big-ip",
    "veeam", "zyxel", "openssh", "linux", "wordpress", "gitlab", "jenkins", "mozilla",
    "firefox", "adobe", "zoom", "okta", "crowdstrike", "check point", "sophos", "qnap",
    "synology", "moveit", "progress", "solarwinds", "kubernetes", "docker", "aws", "azure",
]
EVENT_WORDS = ["ransomware", "cyberangriff", "hackerangriff", "kundendaten", "erpressung",
               "attack on", "data breach", "stolen data", "systems offline", "it-ausfall", "breach", "leak", "zero-day", "0-day", "actively exploited",
               "datenleck", "angriff", "hack", "outage", "ausfall", "botnet", "supply chain",
               "lieferkette", "backdoor", "apt", "spyware", "wiper"]


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=UA, timeout=30, **kw)
    r.raise_for_status()
    return r


def fetch_kev(since: datetime) -> tuple[list[dict], str | None]:
    """Neu in den KEV-Katalog aufgenommene CVEs seit `since`."""
    try:
        data = _get(KEV_URL).json()
    except Exception as e:  # noqa: BLE001
        return [], f"KEV: {e}"
    out = []
    for v in data.get("vulnerabilities", []):
        try:
            added = datetime.strptime(v["dateAdded"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        if added >= since.replace(hour=0, minute=0, second=0, microsecond=0):
            out.append({
                "cve": v.get("cveID"),
                "vendor": v.get("vendorProject"),
                "product": v.get("product"),
                "name": v.get("vulnerabilityName"),
                "description": v.get("shortDescription"),
                "date_added": v.get("dateAdded"),
                "due_date": v.get("dueDate"),
                "ransomware": v.get("knownRansomwareCampaignUse"),
                "action": v.get("requiredAction"),
                "url": f"https://nvd.nist.gov/vuln/detail/{v.get('cveID')}",
            })
    return out, None


def _entry_time(e) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = e.get(key)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    for key in ("published", "updated"):
        if e.get(key):
            try:
                return parsedate_to_datetime(e[key]).astimezone(timezone.utc)
            except Exception:  # noqa: BLE001
                pass
    return None


def fetch_feeds(since: datetime) -> tuple[list[dict], list[str]]:
    items, errors = [], []
    for name, url, lang, weight in FEEDS:
        try:
            parsed = feedparser.parse(_get(url).content)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
            continue
        n = 0
        for e in parsed.entries:
            t = _entry_time(e)
            # CISA rundet Zeiten auf 12:00 UTC -> Datum großzügig vergleichen
            if t is None or t < since - timedelta(hours=14):
                continue
            title = (e.get("title") or "").strip()
            summary = re.sub(r"<[^>]+>", " ", e.get("summary", "") or "")
            summary = re.sub(r"\s+", " ", summary).strip()[:600]
            items.append({
                "source": name, "lang": lang, "weight": weight,
                "title": title, "summary": summary, "url": e.get("link", ""),
                "published": t.isoformat(),
                "cves": sorted({c.upper() for c in CVE_RE.findall(title + " " + summary)}),
            })
            n += 1
        if n == 0 and not parsed.entries:
            errors.append(f"{name}: Feed leer")
    return items, errors


def fetch_epss(cves: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for i in range(0, len(cves), 80):
        chunk = cves[i:i + 80]
        try:
            data = _get(EPSS_URL, params={"cve": ",".join(chunk)}).json()
            for row in data.get("data", []):
                out[row["cve"].upper()] = float(row.get("epss", 0))
        except Exception:  # noqa: BLE001
            pass
    return out


def fetch_cvss(cves: list[str], limit: int = 12) -> dict[str, dict]:
    """CVSS aus der NVD (ohne API-Key: max. 5 Abrufe / 30 s -> sparsam)."""
    out: dict[str, dict] = {}
    for cve in cves[:limit]:
        try:
            data = _get(NVD_URL, params={"cveId": cve}).json()
            vulns = data.get("vulnerabilities") or []
            if vulns:
                metrics = vulns[0]["cve"].get("metrics", {})
                for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30"):
                    if metrics.get(key):
                        d = metrics[key][0]["cvssData"]
                        out[cve] = {"score": d.get("baseScore"), "severity": d.get("baseSeverity"),
                                    "version": d.get("version")}
                        break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(6.5)
    return out


def build_candidates(kev: list[dict], items: list[dict]) -> list[dict]:
    """Fasst KEV-Einträge und Meldungen zu Kandidaten zusammen und vergibt Punkte."""
    cands: dict[str, dict] = {}

    def key_for(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()[:60]

    for k in kev:
        cands[k["cve"]] = {"id": k["cve"], "kind": "cve", "kev": k, "items": [], "cves": [k["cve"]]}

    for it in items:
        if it["cves"]:
            for c in it["cves"]:
                cands.setdefault(c, {"id": c, "kind": "cve", "kev": None, "items": [], "cves": [c]})
                cands[c]["items"].append(it)
        else:
            k = key_for(it["title"])
            cands.setdefault(k, {"id": k, "kind": "event", "kev": None, "items": [], "cves": []})
            cands[k]["items"].append(it)
    return list(cands.values())


COMMUNITY = [  # was Praktiker gerade diskutieren (Interesse-Signal wie "Reddit/Foren" im Video)
    ("r/netsec", "https://www.reddit.com/r/netsec/top/.rss?t=day"),
    ("r/cybersecurity", "https://www.reddit.com/r/cybersecurity/top/.rss?t=day"),
    ("r/sysadmin", "https://www.reddit.com/r/sysadmin/top/.rss?t=day"),
]


def fetch_community() -> tuple[list[dict], list[str]]:
    """Titel, die heute in der Community viel Aufmerksamkeit bekommen (Reddit-Top, Hacker News)."""
    import feedparser
    out, errors = [], []
    for name, url in COMMUNITY:
        try:
            r = requests.get(url, headers={"User-Agent": "kev-content-pipeline/1.0 (security news shorts)"}, timeout=20)
            r.raise_for_status()
            for rank, e in enumerate(feedparser.parse(r.content).entries[:25]):
                out.append({"src": name, "title": e.get("title", ""), "weight": max(1.0, 3.0 - rank * 0.1)})
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {type(e).__name__}")
    try:
        r = requests.get("https://hn.algolia.com/api/v1/search", timeout=20, params={
            "tags": "story", "numericFilters": f"created_at_i>{int(__import__('time').time()) - 36 * 3600},points>40",
            "query": "", "hitsPerPage": 100})
        for h in r.json().get("hits", []):
            t = h.get("title") or ""
            out.append({"src": "Hacker News", "title": t, "weight": 1.0 + min(4.0, (h.get("points") or 0) / 150)})
    except Exception as e:  # noqa: BLE001
        errors.append(f"Hacker News: {type(e).__name__}")
    return out, errors


_STOP = {"the", "and", "for", "with", "from", "this", "that", "über", "und", "der", "die", "das", "mit", "von", "security",
         "vulnerability", "vulnerabilities", "attack", "attacks", "update", "updates", "patch", "flaw", "critical", "new",
         "exploit", "exploited", "lücke", "angriff", "server", "users", "data"}


def community_interest(c: dict, community: list[dict]) -> tuple[float, list[str]]:
    """Wie stark wird das Thema in der Community diskutiert? CVE-Nummer oder Hersteller/Produkt im Titel."""
    keys = {cv.lower() for cv in c["cves"]}
    if c["kev"]:
        for f in ("vendor", "product"):
            for w in re.findall(r"[a-z0-9][a-z0-9.\-]{3,}", (c["kev"].get(f) or "").lower()):
                if w not in _STOP:
                    keys.add(w)
    for i in c["items"][:3]:
        for w in re.findall(r"\b[A-Z][A-Za-z0-9]{3,}\b", i["title"]):  # Eigennamen (Produkte, Firmen)
            if w.lower() not in _STOP:
                keys.add(w.lower())
    pts, hits = 0.0, []
    for p in community:
        t = p["title"].lower()
        if any(k in t for k in keys):
            pts += p["weight"]
            hits.append(f'{p["src"]}: {p["title"][:90]}')
    return pts, hits[:4]


def score(c: dict, epss: dict, cvss: dict, community: list[dict] | None = None) -> float:
    s = 0.0
    text = " ".join([(c["kev"] or {}).get("vendor", "") or "", (c["kev"] or {}).get("product", "") or ""]
                    + [i["title"] + " " + i["summary"] for i in c["items"]]).lower()
    if c["kev"]:
        s += 40
        if (c["kev"].get("ransomware") or "").lower() == "known":
            s += 10
    sources = {i["source"] for i in c["items"]}
    s += 8 * len(sources) + sum(i["weight"] for i in c["items"]) * 2
    for cve in c["cves"]:
        s += 30 * epss.get(cve, 0)
        sc = (cvss.get(cve) or {}).get("score")
        if sc:
            s += max(0, sc - 6) * 4
    if any(v in text for v in BIG_VENDORS):
        s += 12
    if any(w in text for w in EVENT_WORDS):
        s += 8
    if any(i["lang"] == "de" for i in c["items"]):
        s += 4  # DACH-Bezug
    if community:
        pts, hits = community_interest(c, community)
        c["community"] = hits
        s += min(25.0, pts * 4)  # Interesse der Leute, gedeckelt (Relevanz bleibt wichtiger als Hype)
    c["score"] = round(s, 1)
    return s
