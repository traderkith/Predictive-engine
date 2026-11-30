#!/bin/bash
# Double-click this file in Finder to start the oil geopolitics portal.
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "First start: installing uv (a small Python helper, one time only)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"

if [ ! -f .env ]; then cp .env.example .env; fi

echo "Starting the portal. The first start downloads Python packages and takes a minute."
uv run python -m backend
