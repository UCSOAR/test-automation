"""Tiny expectation language, evaluated host-side against a test's values.

    "pressure_pa in [85000,92000]; temp_c in [-20,60]"   inclusive range
    "id in {0x6C,0x47}"                                   set membership
    "jedec==0xEF4018"  "err!=0"  "heap_free>=4096"        ==  !=  <  <=  >  >=
    "sw~^ROM"                                             regex search
    "status==SKIP"                                        'status' is always present

Numbers accept 0x.., 0b.., floats, 1e3. Clauses are separated by ';'.
"""
from __future__ import annotations

import operator
import re

_CLAUSE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*(==|!=|<=|>=|<|>|~| in )\s*(.+?)\s*$")
_OPS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
        ">": operator.gt, ">=": operator.ge}


def _num(s: str):
    s = s.strip()
    try:
        return int(s, 0)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s.strip("'\"")


def parse(expr: str) -> list[tuple[str, str, str]]:
    out = []
    for raw in filter(None, (c.strip() for c in (expr or "").split(";"))):
        m = _CLAUSE.match(raw)
        if not m:
            raise ValueError(f"bad expectation clause: {raw!r}")
        out.append((m.group(1), m.group(2).strip(), m.group(3)))
    return out


def check(expr: str, values: dict) -> list[str]:
    """Return a list of human-readable failures (empty = pass)."""
    fails = []
    for key, op, rhs in parse(expr):
        if key not in values:
            fails.append(f"{key}: missing (board reported {sorted(values) or 'nothing'})")
            continue
        v = values[key]
        if op == "~":
            ok = re.search(rhs, str(v)) is not None
            want = f"~ /{rhs}/"
        elif op == "in":
            if rhs.startswith("[") and rhs.endswith("]"):
                lo, hi = (_num(x) for x in rhs[1:-1].split(","))
                ok = isinstance(v, (int, float)) and lo <= v <= hi
            elif rhs.startswith("{") and rhs.endswith("}"):
                ok = v in {_num(x) for x in rhs[1:-1].split(",")}
            else:
                raise ValueError(f"'in' needs [lo,hi] or {{a,b}}: {rhs!r}")
            want = f"in {rhs}"
        else:
            r = _num(rhs)
            try:
                ok = _OPS[op](v, r)
            except TypeError:
                ok = False
            want = f"{op} {rhs}"
        if not ok:
            shown = hex(v) if isinstance(v, int) and ("0x" in rhs.lower()) else v
            fails.append(f"{key} = {shown}, expected {want}")
    return fails
