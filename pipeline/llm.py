"""Gemini-Anbindung (Gratisstufe). Sucht selbst ein funktionierendes Flash-Modell."""
from __future__ import annotations

import json
import os
import re
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
PREFERRED = ["gemini-3-flash", "gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash"]
AVAILABLE: list[str] = []


def _key() -> str:
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if not k:
        raise RuntimeError("Secret GEMINI_API_KEY fehlt")
    return k


def _headers() -> dict:
    # Key im Header statt in der URL -> taucht nie in Fehlermeldungen/Logs auf
    return {"x-goog-api-key": _key(), "Content-Type": "application/json"}


def redact(text: str) -> str:
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if k:
        text = text.replace(k, "***")
    return re.sub(r"key=[^&\s\"']+", "key=***", text)


def candidate_models() -> list[str]:
    if os.environ.get("GEMINI_MODEL"):
        return [os.environ["GEMINI_MODEL"]]
    r = requests.get(f"{API}/models", headers=_headers(), params={"pageSize": 200}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Modellliste nicht abrufbar: HTTP {r.status_code} {redact(r.text[:300])}")
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    AVAILABLE[:] = names
    ordered: list[str] = []
    for p in PREFERRED:
        ordered += [n for n in names if n == p]
    for p in PREFERRED:
        ordered += sorted([n for n in names if n.startswith(p + "-") and "lite" not in n
                           and "image" not in n and "tts" not in n and "live" not in n], reverse=True)
    ordered += sorted([n for n in names if "flash" in n and "image" not in n and "tts" not in n
                       and "live" not in n], reverse=True)
    ordered += names
    seen, out = set(), []
    for n in ordered:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def generate_json(prompt: str, retries: int = 3, images: list[bytes] | None = None) -> tuple[dict, str]:
    """images: optionale PNG-Bilder (z. B. Standbilder für den Video-Prüfer)."""
    import base64
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/png", "data": base64.b64encode(b).decode()}}
                                  for b in (images or [])]
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
    }
    errors = []
    for model in candidate_models()[:8]:
        for attempt in range(retries):
            try:
                r = requests.post(f"{API}/models/{model}:generateContent", headers=_headers(),
                                  json=body, timeout=180)
            except requests.RequestException as e:
                errors.append(f"{model}: {redact(str(e))[:150]}")
                time.sleep(5)
                continue
            if r.status_code in (404, 400, 403):
                errors.append(f"{model}: HTTP {r.status_code} {redact(r.text[:150])}")
                break  # nächstes Modell
            if r.status_code in (429, 500, 503):
                errors.append(f"{model}: HTTP {r.status_code}")
                time.sleep(20 * (attempt + 1))
                continue
            try:
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text), model
            except (KeyError, IndexError, ValueError) as e:
                errors.append(f"{model}: Antwort nicht lesbar ({e})")
                time.sleep(3)
    raise RuntimeError("Gemini fehlgeschlagen: " + " | ".join(errors[-6:]))


def generate_grounded(prompt: str) -> tuple[str, list[dict], str]:
    """Antwort mit Google-Suche (Grounding). Liefert Text, gefundene Quellen [{uri, title}] und Modellname."""
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.2}}
    errors = []
    for model in candidate_models()[:4]:
        try:
            r = requests.post(f"{API}/models/{model}:generateContent", headers=_headers(), json=body, timeout=180)
        except requests.RequestException as e:
            errors.append(f"{model}: {redact(str(e))[:120]}")
            continue
        if r.status_code != 200:
            errors.append(f"{model}: HTTP {r.status_code}")
            continue
        try:
            cand = r.json()["candidates"][0]
            text = "".join(p.get("text", "") for p in cand["content"]["parts"])
            chunks = (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
            srcs = [{"uri": c["web"]["uri"], "title": c["web"].get("title", "")} for c in chunks if c.get("web")]
            return text, srcs, model
        except (KeyError, IndexError, ValueError) as e:
            errors.append(f"{model}: {e}")
    raise RuntimeError("Recherche mit Google-Suche fehlgeschlagen: " + " | ".join(errors[-4:]))
