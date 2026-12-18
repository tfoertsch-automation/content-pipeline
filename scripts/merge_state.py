"""Löst Konflikte beim Zurückschreiben von state/ automatisch (während git pull --rebase).
telegram.json: höchster Offset + alle gemerkten Nachrichten beider Seiten. Andere Dateien: unsere neue Fassung."""
import json
import subprocess


def show(stage: str, path: str):
    r = subprocess.run(["git", "show", f":{stage}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


files = subprocess.run(["git", "diff", "--name-only", "--diff-filter=U"], capture_output=True, text=True).stdout.split()
for f in files:
    if f.endswith("telegram.json"):
        up, mine = json.loads(show("2", f) or "{}"), json.loads(show("3", f) or "{}")  # 2 = origin, 3 = unser Commit
        out = {**up, **mine}
        out["offset"] = max(up.get("offset", 0), mine.get("offset", 0))
        out["messages"] = {**up.get("messages", {}), **mine.get("messages", {})}
        open(f, "w").write(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        subprocess.run(["git", "checkout", "--theirs", "--", f], check=False)
    subprocess.run(["git", "add", "--", f], check=True)
    print("Konflikt gelöst:", f)
