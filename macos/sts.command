#!/usr/bin/env sh
# Double-click in macOS Finder to launch the SOAR test dashboard.
set -e
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
exec "$ROOT/sts" "$@"
