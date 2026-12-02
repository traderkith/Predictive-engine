#!/bin/bash
# Double-click this file in Finder to start the oil geopolitics portal.
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "First start: installing uv (a small Python helper, one time only)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"

if [ ! -f .env ]; then cp .env.example .env; fi

# Get the newest version of the portal from GitHub (skipped if offline).
if [ -d .git ]; then
  echo "Checking for updates..."
  git pull --ff-only origin main || echo "Could not update right now. Starting the version you have."
else
  echo "Note: this folder was not downloaded with git, so it can't update itself."
fi

# Stop an older copy of the portal that may still be running.
OLD=$(lsof -ti tcp:8800 2>/dev/null)
if [ -n "$OLD" ]; then
  echo "Stopping the portal that was already running..."
  kill $OLD 2>/dev/null; sleep 2
fi

echo "Starting the portal. The first start downloads Python packages and takes a minute."
uv run python -m backend
