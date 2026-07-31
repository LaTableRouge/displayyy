#!/usr/bin/env bash
# Validate branch name on push (mirrors validate-branch-name in husky pre-push).
set -euo pipefail

branch="$(git rev-parse --abbrev-ref HEAD)"

# Allow protected branches (pushing them is fine; committing on them is blocked separately)
# and conventional topic branches.
pattern='^(main|master)$|^(feature|fix|hotfix|chore|docs|refactor|release)/.+$'

if [[ ! "$branch" =~ $pattern ]]; then
	echo "[ERROR] Branch '${branch}' does not match:"
	echo "  main | master | feature/* | fix/* | hotfix/* | chore/* | docs/* | refactor/* | release/*"
	echo "Rename with: git branch -m <current-name> <new-name>"
	exit 1
fi
