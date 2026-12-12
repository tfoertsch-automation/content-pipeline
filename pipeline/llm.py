"""Gemini-Anbindung (Gratisstufe). Sucht selbst ein verfügbares Flash-Modell."""
from __future__ import annotations

import json
import os
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
PREFERRED = ["gemini-3-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"]


def _key() -> str:
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if not k:
        raise RuntimeError("Secret GEMINI_API_KEY fehlt")
    return k


def pick_model() -> str:
    if os.environ.get("GEMINI_MODEL"):
        return os.environ["GEMINI_MODEL"]
    r = requests.get(f"{API}/models", params={"key": _key(), "pageSize": 200}, timeout=30)
    r.raise_for_status()
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    for p in PREFERRED:
        for n in names:
            if n == p or (n.startswith(p + "-") and "preview" not in n and "lite" not in n):
                return n
    flash = [n for n in names if "flash" in n and "lite" not in n and "image" not in n and "tts" not in n]
    if flash:
        return sorted(flash)[-1]
    if names:
        return names[0]
    raise RuntimeError("Kein Gemini-Modell verfügbar")


def generate_json(prompt: str, model: str | None = None, retries: int = 3) -> tuple[dict, str]:
    model = model or pick_model()
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
    }
    last = None
    for attempt in range(retries):
        try:
            r = requests.post(f"{API}/models/{model}:generateContent", params={"key": _key()},
                              json=body, timeout=180)
            if r.status_code in (429, 500, 503):
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), model
        except (KeyError, json.JSONDecodeError) as e:
            last = f"Antwort nicht lesbar: {e}"
            time.sleep(5)
    raise RuntimeError(f"Gemini fehlgeschlagen ({model}): {last}")
