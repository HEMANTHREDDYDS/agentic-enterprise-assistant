#!/usr/bin/env bash
# Full local check before a release: every test (including the ones
# that need PostgreSQL and Ollama) and the evaluation quality gate.
# CI on GitHub runs only the offline tests; run this on your machine.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-venv/bin/python}"

echo "== Offline tests (same as CI)"
"$PY" -m pytest tests/ -m "not integration" -q

echo "== Integration tests (PostgreSQL + Ollama)"
"$PY" -m pytest tests/ -m integration -q

echo "== Evaluation quality gate"
"$PY" -m evaluation.run_eval --gate

echo "All checks passed."
