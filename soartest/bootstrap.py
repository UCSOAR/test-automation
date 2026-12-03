"""First launch in a board repo: set everything up, no manual integration.

`sts` calls `ensure()` before every command. On a board repo that has only the
soar-test folder cloned into it, it writes (once, never overwriting):

  soartest.yaml            config (port auto, commands file, logs)
  test/commands.yaml       `auto: true` - tests come from Components/**/DebugTask.cpp
  sts, sts.cmd, sim, sim.cmd   launchers in the repo root
  .cproject                excludes soar-test from the CubeIDE build (its host files aren't firmware)
  .gitignore               debug_log/, test-reports/, soartest.dashboard.yaml

The SoarOS profiler is added separately (cli._auto_profiler). Every step is a no-op
once done, so this runs on every launch.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .config import CONFIG_NAME, DASH_NAME

SOAR_TEST = Path(__file__).resolve().parents[1]          # the soar-test checkout

CONFIG = """\
# soartest.yaml - written by soar-test on first launch. Every key is optional;
# see soar-test/soartest/templates/soartest.yaml for all of them.
board: {board}

target:
  port: auto            # auto | COM5 | /dev/ttyACM0 | sim (also picked in the dashboard)
  baud: 115200

# Board debug-command tests. test/commands.yaml starts with `auto: true`: one test
# per command in DebugTask.cpp. Add packs or your own expected replies there.
commands: test/commands.yaml

report_dir: test-reports
debug_log: debug_log
"""

COMMANDS = """\
# {board} debug-command tests (soar-test). Run: ./sts (dashboard) or ./sim run cmd
#
# auto: true makes one test per command in {debugtask} (written to
# test/commands.auto.yaml on every launch, so new commands are picked up).
# Entries below win over the auto ones. Shared driver packs: ./sts packs
#   use: [system, profiler, {{pack: flash_mx66, with: {{test_cmd: flash_test}}}}]
#   mycmd: "expected reply"
auto: true
"""

SH = """#!/usr/bin/env sh
# {what}
exec "$(dirname "$0")/soar-test/{name}" "$@"
"""
CMD = """@echo off
rem {what}
call "%~dp0soar-test\\{name}.cmd" %*
"""
LAUNCHERS = {
    "sts": "SOAR test bench. No arguments: opens the dashboard (./sts -h for more).",
    "sim": "Simulated board, no hardware: ./sim (dashboard), ./sim term, ./sim run cmd",
}
IGNORE = ["debug_log/", "test-reports/", DASH_NAME]


def is_board(d: Path) -> bool:
    return (d / ".cproject").is_file() or (d / "Components").is_dir() or (d / "Core").is_dir()


def board_root(cwd: Path | None = None) -> Path | None:
    """Repo root for a launch with no soartest.yaml: the board repo that holds this
    soar-test checkout, else the current folder if it is a board."""
    cwd = (cwd or Path.cwd()).resolve()
    parent = SOAR_TEST.parent
    if is_board(parent) and (cwd == parent or parent in cwd.parents or cwd == SOAR_TEST):
        return parent
    for d in [cwd, *cwd.parents]:
        if is_board(d):
            return d
    return None


def _write(path: Path, text: str, say, crlf: bool = False) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    say(f"  wrote {path.name}")
    return True


def _exclude_in_cproject(root: Path, say) -> bool:
    """Exclude soar-test from every whole-project source entry (name=""). Boards whose
    .cproject lists source folders one by one (like FCB) don't compile it anyway."""
    p = root / ".cproject"
    if not p.is_file() or SOAR_TEST.parent != root:
        return False
    text = p.read_bytes().decode("utf-8", errors="replace")
    name = SOAR_TEST.name

    def fix(m: re.Match) -> str:
        entry = m.group(0)
        ex = re.search(r'excluding="([^"]*)"', entry)
        if ex:
            if name in ex.group(1).split("|"):
                return entry
            return entry.replace(ex.group(0), f'excluding="{name}|{ex.group(1)}"' if ex.group(1)
                                 else f'excluding="{name}"', 1)
        return entry.replace("<entry ", f'<entry excluding="{name}" ', 1)

    new = re.sub(r'<entry\b[^>]*kind="sourcePath"[^>]*name=""[^>]*/>', fix, text)
    if new == text:
        return False
    p.write_bytes(new.encode("utf-8"))
    say(f"  .cproject: {name} left out of the firmware build")
    return True


def _gitignore(root: Path, say) -> bool:
    if not (root / ".git").exists():
        return False
    p = root / ".gitignore"
    raw = p.read_bytes().decode("utf-8", errors="replace") if p.is_file() else ""
    have = {l.strip().rstrip("/") for l in raw.splitlines()}
    missing = [i for i in IGNORE if i.rstrip("/") not in have]
    if not missing:
        return False
    nl = "\r\n" if "\r\n" in raw else "\n"
    add = ("" if not raw or raw.endswith("\n") else nl) + nl + "# soar-test" + nl + nl.join(missing) + nl
    p.write_bytes((raw + add).encode("utf-8"))
    say(f"  .gitignore: {', '.join(missing)}")
    return True


def ensure(root: Path, say=print) -> list[str]:
    """Set up `root` for soar-test. Returns what changed ([] when already set up)."""
    from .autoconfig import find_debugtask
    done: list[str] = []
    board = re.sub(r"[^a-z0-9]+", "", root.name.lower()) or "board"
    dt = find_debugtask(root)
    dt_rel = dt.relative_to(root).as_posix() if dt else "Components/**/DebugTask.cpp"
    crlf = os.name == "nt"

    if _write(root / CONFIG_NAME, CONFIG.format(board=board), say, crlf):
        done.append(CONFIG_NAME)
    cfg_text = (root / CONFIG_NAME).read_text(encoding="utf-8", errors="replace")
    if re.search(r"^commands:\s*test/commands\.yaml", cfg_text, re.M) and _write(root / "test" / "commands.yaml", COMMANDS.format(board=root.name, debugtask=dt_rel), say, crlf):
        done.append("test/commands.yaml")
    if SOAR_TEST.parent == root:                 # launchers only next to this checkout
        for name, what in LAUNCHERS.items():
            sh = root / name
            if _write(sh, SH.format(what=what, name=name), say):
                try:
                    sh.chmod(0o755)
                except OSError:
                    pass
                done.append(name)
            if _write(root / f"{name}.cmd", CMD.format(what=what, name=name), say, True):
                done.append(f"{name}.cmd")
    if _exclude_in_cproject(root, say):
        done.append(".cproject")
    if _gitignore(root, say):
        done.append(".gitignore")
    return done


def _same(path: Path, text: str) -> bool:
    try:
        return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n") == text
    except OSError:
        return False


def remove(root: Path, say=print) -> tuple[list[str], list[str]]:
    """Undo ensure(). Files it wrote are deleted only while they are unchanged; edited
    ones are kept (returned as `kept`). Logs and reports are never touched."""
    done: list[str] = []
    kept: list[str] = []
    board = re.sub(r"[^a-z0-9]+", "", root.name.lower()) or "board"
    from .autoconfig import find_debugtask
    dt = find_debugtask(root)
    dt_rel = dt.relative_to(root).as_posix() if dt else "Components/**/DebugTask.cpp"
    generated = {CONFIG_NAME: CONFIG.format(board=board),
                 "test/commands.yaml": COMMANDS.format(board=root.name, debugtask=dt_rel)}
    for name, what in LAUNCHERS.items():
        generated[name] = SH.format(what=what, name=name)
        generated[f"{name}.cmd"] = CMD.format(what=what, name=name)
    for rel, text in generated.items():
        p = root / rel
        if not p.exists():
            continue
        if _same(p, text):
            p.unlink()
            done.append(rel)
        else:
            kept.append(rel)
    for rel in ("test/commands.auto.yaml", DASH_NAME):      # always generated
        if (root / rel).is_file():
            (root / rel).unlink()
            done.append(rel)
    test = root / "test"
    if test.is_dir() and not any(test.iterdir()):
        test.rmdir()

    gi = root / ".gitignore"
    if gi.is_file():
        raw = gi.read_bytes().decode("utf-8", errors="replace")
        nl = "\r\n" if "\r\n" in raw else "\n"
        new = re.sub(r"(\r?\n)?\r?\n# soar-test\r?\n(?:(?:debug_log/|test-reports/|"
                     + re.escape(DASH_NAME) + r")\r?\n)+", nl, raw)
        if new != raw:
            gi.write_bytes(new.encode("utf-8"))
            done.append(".gitignore")

    cp = root / ".cproject"
    if cp.is_file() and SOAR_TEST.parent == root:
        raw = cp.read_bytes().decode("utf-8", errors="replace")
        name = re.escape(SOAR_TEST.name)
        new = re.sub(rf'(?<=excluding="){name}\|', "", raw)
        new = re.sub(rf'excluding="{name}" ', "", new)
        if new != raw:
            cp.write_bytes(new.encode("utf-8"))
            done.append(".cproject (soar-test exclusion)")
    for f in done:
        say(f"  removed {f}")
    return done, kept
