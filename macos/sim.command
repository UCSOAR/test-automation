#!/usr/bin/env sh
# Double-click in macOS Finder to launch the dashboard on the simulated board (no hardware needed).
set -e
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
exec "$ROOT/sim" "$@"
