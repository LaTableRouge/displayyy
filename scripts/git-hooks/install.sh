#!/usr/bin/env bash
# Install Docker-backed git hooks (pre-commit, commit-msg, pre-push).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HOOKS_DIR="$ROOT/.git/hooks"
SRC_DIR="$ROOT/scripts/git-hooks"

if [[ ! -d "$HOOKS_DIR" ]]; then
	echo "[ERROR] Not a git repo (missing .git/hooks)."
	exit 1
fi

chmod +x "$SRC_DIR"/docker-run.sh "$SRC_DIR"/pre-commit "$SRC_DIR"/commit-msg "$SRC_DIR"/pre-push
chmod +x "$SRC_DIR"/warn-todos.sh "$SRC_DIR"/validate-branch-name.sh

for hook in pre-commit commit-msg pre-push; do
	cp "$SRC_DIR/$hook" "$HOOKS_DIR/$hook"
	chmod +x "$HOOKS_DIR/$hook"
	echo "installed .git/hooks/$hook"
done

echo ""
echo "Building hooks image (first time may take a minute)..."
cd "$ROOT"
docker compose build hooks

echo ""
echo "Done. Hooks run via: docker compose run --rm hooks …"
echo "Manual lint:  SKIP=no-commit-to-branch docker compose run --rm hooks run --all-files"
