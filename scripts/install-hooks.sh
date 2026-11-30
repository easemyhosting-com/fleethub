#!/usr/bin/env bash
set -euo pipefail
# Explicit npm run prepare is required because npm lifecycle scripts are disabled.
root="$(git rev-parse --show-toplevel)"
git config --local --unset core.hooksPath 2>/dev/null || true
hooks_dir="$(git rev-parse --git-path hooks)"
mkdir -p "$hooks_dir"
for hook in commit-msg pre-commit pre-push; do
  ln -sfn "$root/.githooks/$hook" "$hooks_dir/$hook"
done
printf '%s\n' 'Installed repository-local hooks into Git hooks directory. Install gitleaks before committing.'
