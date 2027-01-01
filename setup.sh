#!/bin/bash
# Sets Wingman up inside this folder. Nothing is installed elsewhere; delete the folder to remove it.
set -e
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
need() { echo "Missing: $1. Install it with: $2" >&2; missing=1; }

[ "$(uname)" = "Darwin" ] || { echo "Wingman runs on macOS." >&2; exit 1; }

python=""
for p in python3.12 python3.13 python3.11; do
  command -v "$p" >/dev/null && { python="$p"; break; }
done
missing=""
[ -n "$python" ] || need "Python 3.11 to 3.13" "brew install python@3.12"
command -v ffmpeg >/dev/null || need "ffmpeg" "brew install ffmpeg"
command -v npm >/dev/null || need "Node.js" "brew install node"
[ -z "$missing" ] || exit 1

say "1/4  Python packages"
[ -x .venv/bin/python ] || "$python" -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

say "2/4  Vision models (about 250 MB, once)"
.venv/bin/python scripts/get_models.py

say "3/4  The HUD"
(cd web && npm ci --silent --no-fund --no-audit && npm run --silent build)

say "4/4  Claude"
if command -v claude >/dev/null; then
  echo "  Found Claude Code. Wingman uses its login."
else
  echo "  Claude Code is not installed. Flying, shots, tracking, scans and the simulator work without it."
  echo "  For talking, riddles and film plans: https://claude.com/claude-code, then run 'claude' once to log in."
fi

say "Done. Start it with ./wingman"
