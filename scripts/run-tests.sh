#!/usr/bin/env sh
set -eu

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

echo "=== Running Spec-as-Source guard test suite ==="
python3 -m unittest discover -s scripts/tests -p 'test_*.py' -v

PROJECT_TEST_CMD="${SPEC_TEST_CMD:-}"
if [ -z "$PROJECT_TEST_CMD" ]; then
  PROJECT_TEST_CMD="$(python3 - <<'PY'
import json
from pathlib import Path

policy_path = Path("openspec/spec-policy.json")
if policy_path.is_file():
    data = json.loads(policy_path.read_text(encoding="utf-8"))
    print(str(data.get("test_command", "")).strip())
PY
)"
fi

if [ -n "$PROJECT_TEST_CMD" ]; then
  echo ""
  echo "=== Running project test suite: $PROJECT_TEST_CMD ==="
  sh -c "$PROJECT_TEST_CMD"
else
  echo ""
  echo "Note: No project test command configured yet."
  echo "      Set \"test_command\" in openspec/spec-policy.json (e.g., \"pytest\", \"npm test\", \"go test ./...\")."
fi
