#!/usr/bin/env bash
# Non-blocking: warn if staged files still contain TODO/FIXME.
set -euo pipefail

if [[ $# -eq 0 ]]; then
	exit 0
fi

matches="$(grep -nE 'TODO|FIXME' "$@" 2>/dev/null || true)"
if [[ -n "$matches" ]]; then
	echo "[WARN] TODO/FIXME still present in staged files:"
	echo "$matches"
fi
exit 0
