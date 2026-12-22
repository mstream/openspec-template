#!/usr/bin/env sh
set -eu

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required to run Spec-as-Source hooks and checks." >&2
  exit 1
fi

PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
echo "Using Python $PY_VER"

chmod +x spec .githooks/* scripts/*.sh scripts/*.py 2>/dev/null || true
git config core.hooksPath .githooks
echo "Configured git core.hooksPath=.githooks"

if command -v openspec >/dev/null 2>&1; then
  echo "Found OpenSpec CLI: $(openspec --version 2>/dev/null || echo installed)"
else
  echo "Note: Optional OpenSpec CLI not installed locally (CI will run it via npx)."
  echo "      Install locally with: npm install -g @fission-ai/openspec@latest"
fi

CONFIGURE_RULESET=0
if [ "${1:-}" = "--configure-github-ruleset" ]; then
  CONFIGURE_RULESET=1
  shift
fi

echo ""
python3 scripts/spec_guard.py status

if [ "$CONFIGURE_RULESET" -eq 1 ]; then
  echo ""
  python3 scripts/configure-github-ruleset.py "$@"
fi
