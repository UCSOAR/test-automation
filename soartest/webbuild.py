"""Build the dashboard page when it is missing or older than its sources.

Called by `sts dash` (and plain `./sts`), so nobody has to remember
`npm install && npm run build` after pulling. Needs Node.js (npm on PATH);
without it the last built page is served and a hint is printed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

DASH = Path(__file__).resolve().parent.parent / "dashboard"
DIST = DASH / "dist" / "index.html"
SOURCES = ("src", "index.html", "vite.config.js", "svelte.config.js", "package.json", "package-lock.json")


def _newest(paths) -> float:
    t = 0.0
    for p in paths:
        if p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    t = max(t, f.stat().st_mtime)
        elif p.is_file():
            t = max(t, p.stat().st_mtime)
    return t


def needs_build() -> bool:
    if not (DASH / "package.json").is_file():
        return False
    return not DIST.is_file() or _newest(DASH / s for s in SOURCES) > DIST.stat().st_mtime


def needs_install() -> bool:
    marker = DASH / "node_modules" / ".package-lock.json"       # written by every npm install
    if not marker.is_file():
        return True
    return _newest([DASH / "package.json", DASH / "package-lock.json"]) > marker.stat().st_mtime


def _npm(args: list[str]) -> subprocess.CompletedProcess:
    if os.name == "nt":                     # npm is npm.cmd on Windows: run it through cmd
        return subprocess.run("npm " + " ".join(args), cwd=DASH, shell=True,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    return subprocess.run(["npm", *args], cwd=DASH, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def ensure_built(say=print) -> bool:
    """Build if needed. Returns True when an up-to-date page is there."""
    if not needs_build():
        return True
    have_old = DIST.is_file()
    if not shutil.which("npm"):
        say("[dash] the dashboard page needs building but Node.js (npm) isn't installed. "
            "Get it from https://nodejs.org" + (" - showing the last built page for now." if have_old else "."))
        return False
    steps = ([["install"]] if needs_install() else []) + [["run", "build"]]
    for args in steps:
        say(f"[dash] npm {' '.join(args)} (dashboard changed since the last build, one time)...")
        r = _npm(args)
        if r.returncode != 0:
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-15:])
            say(f"[dash] npm {' '.join(args)} failed:\n{tail}")
            if have_old:
                say("[dash] showing the last built page instead.")
            return False
    say("[dash] page built.")
    return True
