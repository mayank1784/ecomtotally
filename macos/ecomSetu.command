#!/usr/bin/env bash
# ecomSetu launcher for macOS — double-click to run (Option A, recommended).
# First run sets up a private Python environment (a few minutes, needs internet);
# every run after that starts in seconds and opens the app in its own window.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x ".venv/bin/python" ]; then
  echo "============================================================"
  echo "  First-time setup — runs once, takes a few minutes."
  echo "============================================================"
  PY="$(command -v python3.12 || command -v python3 || true)"
  if [ -z "$PY" ]; then
    echo "ERROR: Python 3 not found. Install Python 3.12 from https://www.python.org/downloads/"
    read -r -p "Press Return to close…" _; exit 1
  fi
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
  echo "Setup complete."
fi

echo
echo "Starting ecomSetu — a window opens in a few seconds."
echo "Keep THIS Terminal window open while you use the app; close it to stop."
echo
.venv/bin/python run_app.py
echo
echo "ecomSetu has stopped."
read -r -p "Press Return to close…" _
