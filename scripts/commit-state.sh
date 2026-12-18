#!/usr/bin/env bash
# Schreibt state/ zurück ins Repo (Status, Themen, Auswahl).
set -euo pipefail
git config user.name "kev-pipeline"
git config user.email "kev-pipeline@users.noreply.github.com"
git add state/ 2>/dev/null || true
if git diff --cached --quiet; then echo "Nichts zu speichern."; exit 0; fi
git commit -m "state: $1 [skip ci]"
for i in 1 2 3 4; do
  if ! git pull --rebase --quiet origin main; then
    # Konflikt (meist telegram.json, weil zwei Läufe gleichzeitig Nachrichten abgeholt haben): automatisch lösen
    n=0
    while { [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; } && [ $n -lt 10 ]; do
      python3 scripts/merge_state.py
      GIT_EDITOR=true git rebase --continue || true
      n=$((n+1))
    done
    if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then git rebase --abort; fi
  fi
  git push --quiet origin HEAD:main && exit 0
  sleep 5
done
echo "Push fehlgeschlagen" >&2; exit 1
