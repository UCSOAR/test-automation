"""Command packs: reusable debug-command tests, one per driver.

Different boards name their debug commands differently (DAQ: `baro1`, PBB: `ptc`)
but run the same driver code underneath (PeripheralDriversSubmodule), which prints
the same thing. A pack describes the driver's output once; a board only says which
command name triggers it:

    # <board>/test/commands.yaml        (soartest.yaml:  commands: test/commands.yaml)
    use:
      - system                                  # SoarOS DebugTask: sysinfo, sysreset, unknown
      - pack: baro_ms56xx
        as: baro07                              # block name -> tests cmd.baro07.read
        with: {cmd: baro1, label: Baro07}       # this board's command + print label
      - pack: flash_mx66
        skip: [clear]                           # leave out tests you don't want
    can:                                        # board-only commands, same syntax as before
      airbrakes: "Sending CAN"

Packs are looked up in <board>/test/packs/, next to the commands file, then in
soar-test's own soartest/packs/. `${name}` in a pack is replaced by its params.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import yaml

PACK_DIR = Path(__file__).parent / "packs"
_VAR = re.compile(r"\$\{(\w+)\}")


def _subst(v, params: dict, where: str):
    if isinstance(v, str):
        def rep(m):
            if m.group(1) not in params:
                raise SystemExit(f"{where}: no param '{m.group(1)}' (have: {', '.join(params)})")
            return str(params[m.group(1)])
        return _VAR.sub(rep, v)
    if isinstance(v, list):
        return [_subst(x, params, where) for x in v]
    if isinstance(v, dict):
        return {k: _subst(x, params, where) for k, x in v.items()}
    return v


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def find_pack(name: str, dirs: list[Path]) -> Path:
    for d in dirs:
        for cand in (d / f"{name}.yaml", d / name):
            if cand.is_file():
                return cand
    known = sorted({p.stem for d in dirs if d.is_dir() for p in d.glob("*.yaml")})
    raise SystemExit(f"unknown command pack '{name}'. available: {', '.join(known)}")


def load_pack(name: str, dirs: list[Path]) -> dict:
    return yaml.safe_load(find_pack(name, dirs).read_text(encoding="utf-8")) or {}


def available(dirs: list[Path] | None = None) -> list[dict]:
    """Every pack with its description and params (for `sts packs` / docs)."""
    out = []
    for d in dirs or [PACK_DIR]:
        for p in sorted(d.glob("*.yaml")) if d.is_dir() else []:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            out.append({"name": p.stem, "about": data.get("about", ""), "drivers": data.get("drivers", ""),
                        "params": data.get("params") or {}, "commands": list((data.get("commands") or {}).keys()),
                        "path": str(p)})
    return out


def expand(tree: dict, dirs: list[Path]) -> dict:
    tree = dict(tree or {})
    uses = tree.pop("use", None) or []
    out: dict = {}
    for u in uses:
        u = {"pack": u} if isinstance(u, str) else dict(u)
        name = u["pack"]
        data = load_pack(name, dirs)
        params = {**(data.get("params") or {}), **(u.get("with") or {})}
        cmds = _subst(data.get("commands") or {}, params, f"pack {name}")
        for s in u.get("skip") or []:
            cmds.pop(s, None)
        block = u.get("as") or data.get("block") or name
        out[block] = _merge(out.get(block, {}), cmds)
    return _merge(out, tree)                         # the board's own entries win


def load_commands(spec, root: str | Path) -> dict:
    """`commands:` as a tree, or a file name (relative to soartest.yaml); expands `use:`."""
    root = Path(root)
    if spec is None or spec == "":
        return {}
    base = root
    if isinstance(spec, str):
        path = (root / spec) if not Path(spec).is_absolute() else Path(spec)
        if not path.is_file():
            raise SystemExit(f"commands file not found: {path}")
        base = path.parent
        spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    dirs = [base / "packs", root / "test" / "packs", PACK_DIR]
    spec = dict(spec)
    auto = spec.pop("auto", None)
    manual = expand(spec, dirs)
    if not auto:
        return manual
    return merge_auto(manual, auto, root, dirs)


def merge_auto(manual: dict, auto, root: Path, dirs: list[Path]) -> dict:
    """Add tests generated from the board's DebugTask.cpp (see autoconfig.py).
    `auto: true`, or `auto: {skip: [cmd, ...]}` to leave commands out.
    A command already tested in `manual` is not added again."""
    from .autoconfig import auto_tree
    from .commands import parse
    tree = auto_tree(root)
    if not tree:
        return manual
    skip = set((auto.get("skip") if isinstance(auto, dict) else None) or [])
    have = {c.send for c in parse(manual)}
    generated = expand(tree, dirs)
    for c in parse(generated):
        if c.send in have or c.send in skip:
            _drop(generated, c.name.split(".")[1:])
    return _merge(generated, manual)                 # the board's own file wins


def _drop(tree: dict, path: list[str]) -> None:
    node, stack = tree, []
    for p in path[:-1]:
        if not isinstance(node.get(p), dict):
            return
        stack.append((node, p))
        node = node[p]
    node.pop(path[-1], None)
    from .commands import SETTINGS
    for parent, key in reversed(stack):            # remove blocks left with only settings
        if all(k in SETTINGS for k in parent[key]):
            parent.pop(key)
