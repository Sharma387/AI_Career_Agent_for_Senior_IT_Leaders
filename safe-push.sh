#!/usr/bin/env bash
set -Eeuo pipefail

# Safe GitHub push helper
# Default branch: main
# Does not auto-stage or auto-commit project changes.

BRANCH="$(git branch --show-current)"
REMOTE="origin"

if [ -z "$BRANCH" ]; then
  echo "STOP: Could not determine the current branch." >&2
  exit 1
fi

green() { printf '\033[0;32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[0;33m%s\033[0m\n' "$*"; }
red() { printf '\033[0;31m%s\033[0m\n' "$*" >&2; }
stop() { red "STOP: $*"; exit 1; }

# 1. Verify repository
ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" ||
  stop "This is not a Git repository."
cd "$ROOT"

[ "$(git branch --show-current)" = "$BRANCH" ] ||
  stop "Current branch is not '$BRANCH'. Switch branches deliberately first."

git remote get-url "$REMOTE" >/dev/null 2>&1 ||
  stop "Remote '$REMOTE' is missing."

green "Repository: $ROOT"
green "Branch: $BRANCH"

# 2. Check Git whitespace/conflict errors
git diff --check || stop "Working-tree diff check failed."
git diff --cached --check || stop "Staged diff check failed."

# 3. Warn about likely sensitive files in staged changes
if git diff --cached --name-only | grep -Eiq \
  '(^|/)\.env($|\.)|(^|/)(secrets?|credentials?)(/|$)|(^|/).*credential.*|(^|/).*secret.*|(^|/).*\.pem$|(^|/).*\.key$|(^|/).*\.p12$|(^|/).*\.pfx$|(^|/).*id_rsa$|(^|/).*\.sqlite3?$|(^|/)raw\.json$|(^|/).*\.wav$|(^|/).*\.mp3$|(^|/).*\.m4a$'; then
  red "Potentially sensitive files are staged:"
  git diff --cached --name-only | grep -Ei \
    '(^|/)\.env($|\.)|(^|/)(secrets?|credentials?)(/|$)|(^|/).*credential.*|(^|/).*secret.*|(^|/).*\.pem$|(^|/).*\.key$|(^|/).*\.p12$|(^|/).*\.pfx$|(^|/).*id_rsa$|(^|/).*\.sqlite3?$|(^|/)raw\.json$|(^|/).*\.wav$|(^|/).*\.mp3$|(^|/).*\.m4a$' || true
  stop "Review the staged files and .gitignore before continuing."
fi

# 4. Refuse to push uncommitted changes
if ! git diff --quiet || ! git diff --cached --quiet || \
   [ -n "$(git ls-files --others --exclude-standard)" ]; then
  yellow "You have uncommitted or untracked files."
  git status --short
  echo
  echo "Review and stage only the files you intend to commit."
  echo "Then commit them and rerun this script."
  exit 2
fi

# 5. Ensure local main is based on current remote main
git fetch "$REMOTE" "$BRANCH" ||
  stop "Could not fetch remote branch."

LOCAL="$(git rev-parse HEAD)"
REMOTE_SHA="$(git rev-parse "$REMOTE/$BRANCH")"
BASE="$(git merge-base HEAD "$REMOTE/$BRANCH")"

[ "$BASE" = "$REMOTE_SHA" ] ||
  stop "Remote has commits missing locally. Review and integrate them first."

if [ "$LOCAL" = "$REMOTE_SHA" ]; then
  green "Already up to date. Nothing to push."
  exit 0
fi

# 6. Show exactly what will be pushed
echo
yellow "Commits to push:"
git log --oneline "$REMOTE/$BRANCH..HEAD"
echo
yellow "Files changed in those commits:"
git diff --stat "$REMOTE/$BRANCH...HEAD"
echo

read -r -p "Push these commits to $REMOTE/$BRANCH? Type PUSH to confirm: " ANSWER
[ "$ANSWER" = "PUSH" ] || stop "Push cancelled."

# 7. Push without force
git push "$REMOTE" "$BRANCH"

green "Push completed."
git status --short --branch
git log -1 --oneline
