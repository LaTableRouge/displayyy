#!/usr/bin/env bash
# Run pre-commit inside Docker (keeps Python tooling off the host).
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

if ! command -v docker >/dev/null 2>&1; then
	echo "[ERROR] Docker is required for git hooks. Install Docker Desktop, or skip with --no-verify."
	exit 1
fi

if ! docker image inspect displayyy-hooks:latest >/dev/null 2>&1; then
	docker compose build hooks
fi

# COMPOSE_BAKE=false avoids a noisy no-op rebuild on every hook run.
exec env COMPOSE_BAKE=false docker compose run --rm -T hooks "$@"
