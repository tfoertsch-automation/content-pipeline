#!/usr/bin/env bash
# Schreibt state/ zurück ins Repo (Status, Themen, Auswahl).
set -euo pipefail
git config user.name "kev-pipeline"
git config user.email "kev-pipeline@users.noreply.github.com"
git add state/ 2>/dev/null || true
if git diff --cached --quiet; then echo "Nichts zu speichern."; exit 0; fi
git commit -m "state: $1 [skip ci]"
for i in 1 2 3; do
  git pull --rebase --quiet origin main && git push --quiet origin HEAD:main && exit 0
  sleep 5
done
echo "Push fehlgeschlagen" >&2; exit 1
