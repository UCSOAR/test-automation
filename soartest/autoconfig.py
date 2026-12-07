"""Auto-configure board command tests from the board's own DebugTask.cpp.

`commands: {auto: true}` (the default when soartest.yaml has no `commands:`)
reads Components/**/DebugTask.cpp, finds every `strcmp(msg, "...")` command,
and turns it into a test:

  * known commands use the shared packs: sysinfo/sysreset -> system,
    profile -> profiler, sensors -> polling_task, flash_test -> flash_mx66
  * any other command expects the first text it SOAR_PRINTs (or, if it prints
    nothing, just that the board doesn't reject it)
  * commands that reset/erase are gated `destructive`; ones that move hardware,
    change rocket state or use CAN/GPIO are gated `manual`
  * commands that never return (while(1)), stream (dump) or take arguments are
    left out, listed at the bottom of the generated file

The result is written to test/commands.auto.yaml (regenerated when DebugTask.cpp
changes) so you can read exactly what runs. Entries you write yourself in the
commands file win: an auto test whose command you already test is dropped.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

AUTO_FILE = Path("test") / "commands.auto.yaml"
_BRANCH = re.compile(r'(?:\bif|\belse\s+if)\s*\(\s*(strcmp|strncmp)\s*\(\s*msg\s*,\s*"((?:[^"\\]|\\.)*)"'
                     r'(?:\s*,\s*[^)]*)?\)\s*==\s*0\s*\)')
_PRINT = re.compile(r'SOAR_PRINT\s*\(\s*"((?:[^"\\]|\\.)*)"')
_DESTRUCTIVE = re.compile(r"reset|clear|erase|destroy|format|wipe|SOAR_ASSERT\s*\(\s*false", re.I)
_MANUAL_NAME = re.compile(r"open|close|launch|abort|coast|recovery|land|arm|fire|ignit|airbrake|shazam|"
                          r"vent|drain|heat|mev|valve|hit_|can|send[0-9]|tare|cal|^s$|^i$|^o$|^e$", re.I)
_MANUAL_BODY = re.compile(r"GPIO::|HAL_GPIO_WritePin|SetRocketState|CANTask|SendCAN|MEV::|Open\(\)|Close\(\)")


def find_debugtask(root: Path) -> Path | None:
    comp = Path(root) / "Components"
    if not comp.is_dir():
        return None
    hits = sorted(p for p in comp.rglob("DebugTask.cpp") if "soar-test" not in p.parts)
    return hits[0] if hits else None


def _strip_comments(src: str) -> str:
    out, i, n = [], 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif src[i] in "\"'":                         # keep string / char literals intact
            q, j = src[i], i + 1
            while j < n and src[j] != q:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


def _handler_body(src: str) -> str:
    m = re.search(r"HandleDebugMessage\s*\([^)]*\)\s*\{", src)
    if not m:
        return ""
    depth, i = 1, m.end()
    while i < len(src) and depth:
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
        i += 1
    return src[m.end():i]


def _unescape(s: str) -> str:
    return (s.replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")
             .replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\"))


def _expect_text(prints: list[str]) -> str:
    """First stable piece of printed text: before any %format, first non-empty line."""
    for p in prints:
        text = re.split(r"%(?!%)", _unescape(p))[0].replace("%%", "%")
        for line in text.splitlines():
            line = line.strip()
            if len(line) >= 4 and not line.startswith("\x1b"):
                return line
    return ""


def _block_after(body: str, i: int) -> str:
    """The statement after an if (...): a {...} block, or one statement up to ';'."""
    while i < len(body) and body[i].isspace():
        i += 1
    if i < len(body) and body[i] == "{":
        depth, j = 1, i + 1
        while j < len(body) and depth:
            depth += {"{": 1, "}": -1}.get(body[j], 0)
            j += 1
        return body[i:j]
    j = body.find(";", i)
    return body[i:(len(body) if j < 0 else j + 1)]


def parse_debugtask(src: str) -> list[dict]:
    """-> [{name, params, prints, loops, destructive, manual}] in source order."""
    body = _handler_body(_strip_comments(src.replace("\r\n", "\n")))
    found = list(_BRANCH.finditer(body))
    cmds = []
    for m in found:
        block = _block_after(body, m.end())
        name = _unescape(m.group(2))
        cmds.append({
            "name": name,
            "params": m.group(1) == "strncmp",
            "prints": _PRINT.findall(block),
            "loops": bool(re.search(r"while\s*\(\s*(1|true)\s*\)", block)),
            "destructive": bool(_DESTRUCTIVE.search(name) or re.search(r"SOAR_ASSERT\s*\(\s*false", block)),
            "manual": bool(_MANUAL_NAME.search(name) or _MANUAL_BODY.search(block)),
        })
    return cmds


def _key(name: str) -> str:
    k = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_")
    return k or "cmd"


def generate(src: str, source_name: str = "DebugTask.cpp") -> tuple[dict, list[str]]:
    """-> (commands tree, notes about left-out commands)."""
    cmds = parse_debugtask(src)
    names = {c["name"] for c in cmds}
    use, debug, notes = [], {}, []
    handled = set()
    if "sysinfo" in names:
        use.append("system")
        handled |= {"sysinfo", "sysreset"}
    if "top" in names:
        stop = "topq" if "topq" in names else next((n for n in names if n.startswith("stop") and "prof" in n), "topq")
        use.append({"pack": "profiler", "with": {"cmd": "top", "stop": stop}})
        handled |= {"top", stop}
    elif "profile" in names:
        stop = next((n for n in names if n.startswith("stop") and "prof" in n), "stop profiling")
        use.append({"pack": "profiler", "with": {"cmd": "profile", "stop": stop}})
        handled |= {"profile", stop}
    if "sensors" in names:
        use.append("polling_task")
        handled.add("sensors")
    if "flash_test" in names:
        entry = {"pack": "flash_mx66", "with": {"test_cmd": "flash_test",
                                                 "clear_cmd": "flash_clear" if "flash_clear" in names else "-"}}
        if "flash_clear" not in names:
            entry["skip"] = ["clear"]
        use.append(entry)
        handled |= {"flash_test", "flash_clear"}
    for c in cmds:
        n = c["name"]
        if n in handled:
            continue
        if c["params"]:
            notes.append(f'"{n}...": takes an argument')
            continue
        if c["loops"]:
            notes.append(f'"{n}": never returns (while(1))')
            continue
        if "dump" in n.lower():
            notes.append(f'"{n}": ' + ("stops a flash dump" if n.lower().startswith("stop")
                                       else "streams the whole flash"))
            continue
        leaf: dict = {}
        if _key(n) != n:
            leaf["send"] = n
        exp = _expect_text(c["prints"])
        if exp:
            leaf["expect"] = re.sub(r"([\\^$.|?*+()\[\]{}])", r"\\\1", exp)
        if c["destructive"]:
            leaf["destructive"] = True
        elif c["manual"]:
            leaf["manual"] = True
        debug[_key(n)] = leaf if (set(leaf) - {"expect"}) or not exp else leaf["expect"]
    tree: dict = {"not": "unknown command", "timeout_ms": 800}
    if use:
        tree["use"] = use
    if debug:
        tree["debug"] = debug
    return tree, notes


def write_auto(root: Path, tree: dict, notes: list[str], source: Path) -> Path:
    path = Path(root) / AUTO_FILE
    head = (f"# AUTO-GENERATED by soar-test from {source.relative_to(root).as_posix()} - don't edit:\n"
            f"# it is rewritten when that file changes. Put your own tests or fixes in your\n"
            f"# commands file; an entry there replaces the auto one for the same command.\n")
    tail = "".join(f"#   {n}\n" for n in notes)
    text = head + yaml.safe_dump(tree, sort_keys=False, allow_unicode=True) + (
        "\n# Left out:\n" + tail if tail else "")
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError:
            pass                                       # read-only checkout: still use it in memory
    return path


def auto_tree(root: Path) -> dict:
    """Commands tree generated from this board's DebugTask.cpp ({} if there is none)."""
    src_path = find_debugtask(root)
    if src_path is None:
        return {}
    tree, notes = generate(src_path.read_text(encoding="utf-8", errors="replace"), src_path.name)
    write_auto(root, tree, notes, src_path)
    return tree
