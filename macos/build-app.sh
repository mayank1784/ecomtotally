#!/usr/bin/env bash
# Build a standalone ecomSetu.app on macOS (Option B — no Python needed to run it).
# Produces dist/ecomSetu.app. Run this on a Mac.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x ".venv/bin/python" ]; then
  PY="$(command -v python3.12 || command -v python3)"
  "$PY" -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

# Ensure icons exist (idempotent).
python scripts/make_icons.py

echo "Building ecomSetu.app (several minutes)…"
pyinstaller --noconfirm --clean macos/ecomsetu-mac.spec

echo
echo "============================================================"
echo "  Done → dist/ecomSetu.app"
echo "  Drag it to /Applications. First launch: right-click → Open"
echo "  (unsigned app; see macos/README.md about Gatekeeper)."
echo "============================================================"
