#!/usr/bin/env bash
# Launch gate (Specializes LAUNCH-GATE-01): the agent must import and its CLI must boot.
# Usage: scripts/nk-launch-gate.sh [worktree]   Python: $NA_PYTHON or python3 (3.14 with project deps).
set -euo pipefail
cd "${1:-.}"
PY="${NA_PYTHON:-python3}"
export HERMES_HOME="$(mktemp -d)"; trap 'rm -rf "$HERMES_HOME"' EXIT
timeout 300 "$PY" -m compileall -q -x '(node_modules|/\.)' agent tools gateway hermes_cli tui_gateway plugins run_agent.py cli.py
timeout 120 "$PY" -c 'import run_agent, cli, hermes_cli.main'
timeout 120 "$PY" -m hermes_cli.main --help >/dev/null
echo "NA-GATE READY"
