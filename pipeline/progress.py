"""Live-Fortschritt je Video für /status.

Die Produktion schreibt ihren aktuellen Schritt in die Datei progress.json auf dem eigenen Branch "progress"
(über die GitHub-API, unabhängig vom state-Commit am Ende des Laufs). /status liest sie von dort."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
from datetime import datetime, timezone

BRANCH, PATH = "progress", "progress.json"
STEPS = {
    "storyboard": ["Recherche & Quellen", "Skript schreiben", "Qualitätsrunden", "Faktencheck", "Szenenbild, Marke, Überschriften & Rechtschreibung",
                   "Storyboard zeichnen & senden"],
    "video": ["Skript übernehmen/überarbeiten", "Stimme DE & EN", "Rendern DE & EN", "Video-Prüfung",
              "Hochladen", "An Telegram senden"],
}
_ctx: dict = {}
_last = 0.0


def _repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "")


def _api(*args: str, data: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", "api", *args], input=data, capture_output=True, text=True, timeout=30)


def read() -> dict:
    if not _repo():
        return {}
    r = _api(f"repos/{_repo()}/contents/{PATH}?ref={BRANCH}")
    if r.returncode != 0:
        return {}
    try:
        d = json.loads(r.stdout)
        return {**json.loads(base64.b64decode(d["content"])), "_sha": d["sha"]}
    except Exception:  # noqa: BLE001
        return {}


def _write(entries: dict) -> None:
    if not _repo() or os.environ.get("MAIL_DRY_RUN") == "1":
        return
    for _ in range(3):  # sha-Konflikt (paralleler Schreiber): neu lesen, erneut versuchen
        cur = read()
        sha = cur.pop("_sha", None)
        cur.update(entries)
        cur = {k: v for k, v in cur.items() if v is not None}
        if not _branch_exists():
            _create_branch()
        body = {"message": "Fortschritt [skip ci]", "branch": BRANCH,
                "content": base64.b64encode(json.dumps(cur, ensure_ascii=False, indent=1).encode()).decode()}
        if sha:
            body["sha"] = sha
        r = _api("-X", "PUT", f"repos/{_repo()}/contents/{PATH}", "--input", "-", data=json.dumps(body))
        if r.returncode == 0:
            return


def _branch_exists() -> bool:
    return _api(f"repos/{_repo()}/branches/{BRANCH}").returncode == 0


def _create_branch() -> None:
    sha = _api(f"repos/{_repo()}/git/ref/heads/main", "-q", ".object.sha").stdout.strip()
    if sha:
        _api("-X", "POST", f"repos/{_repo()}/git/refs", "-f", f"ref=refs/heads/{BRANCH}", "-f", f"sha={sha}")


def start(day: str, kind: str, version: int, stage: str, queue: list[str] | None = None) -> None:
    _ctx.clear()
    _ctx.update(day=day, kind=kind, version=version, stage=stage, started=time.time())
    step(STEPS[stage][0], force=True, queue=queue)


def step(name: str, detail: str = "", force: bool = False, queue: list[str] | None = None) -> None:
    """Aktuellen Schritt melden (höchstens alle 15 s, außer bei Schrittwechsel)."""
    global _last
    if not _ctx:
        return
    changed = name != _ctx.get("step")
    if not (force or changed or time.time() - _last > 15):
        return
    _ctx["step"], _ctx["detail"] = name, detail
    _last = time.time()
    steps = STEPS[_ctx["stage"]]
    entry = {"version": _ctx["version"], "stage": _ctx["stage"], "step": name, "detail": detail,
             "n": steps.index(name) + 1 if name in steps else None, "of": len(steps),
             "started": datetime.fromtimestamp(_ctx["started"], timezone.utc).isoformat(),
             "updated": datetime.now(timezone.utc).isoformat(), "run": os.environ.get("GITHUB_RUN_ID", "")}
    upd = {f"{_ctx['day']}:{_ctx['kind']}": entry}
    if queue is not None:
        upd["_queue"] = {"items": queue, "updated": entry["updated"]}
    try:
        _write(upd)
    except Exception:  # noqa: BLE001 - Fortschritt ist nur Anzeige, nie ein Grund für Abbruch
        pass


def from_log(msg: str) -> None:
    """Schritte aus den Log-Zeilen der Agenten ableiten."""
    if not _ctx:
        return
    st = _ctx["stage"]
    if st == "storyboard":
        if msg.startswith(("Quellen:", "Recherche", "Wissenschaft", "Erklär-Quellen")):
            step("Recherche & Quellen", msg[:80])
        elif msg.startswith("Runde "):
            step("Qualitätsrunden", msg.split(" → ")[0].split(" ✓")[0][:120])
        elif msg.startswith(("Faktencheck", "Korrektur des Faktenprüfers")):
            step("Faktencheck", msg[:80])
        elif msg.startswith(("Szenenbild", "Marken", "Überschriften", "Rechtschreib")):
            step("Szenenbild, Marke, Überschriften & Rechtschreibung", msg[:80])
    else:
        if msg.startswith("Stimme"):
            step("Stimme DE & EN", msg[:80])
        elif msg.startswith("Video-Prüfer"):
            step("Video-Prüfung", msg[:80])


def done(ok: bool = True, note: str = "") -> None:
    if not _ctx:
        return
    key = f"{_ctx['day']}:{_ctx['kind']}"
    try:
        _write({key: None} if ok else {key: {**read().get(key, {}), "step": "Fehler", "detail": note[:120],
                                             "updated": datetime.now(timezone.utc).isoformat()}})
    except Exception:  # noqa: BLE001
        pass
    _ctx.clear()


def clear_queue() -> None:
    try:
        _write({"_queue": None})
    except Exception:  # noqa: BLE001
        pass
