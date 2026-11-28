// Mirror of soartest/commands.py: flatten the nested `commands:` tree into
// editable rows and rebuild it, keeping block-level settings intact.
export const SETTINGS = new Set(['send', 'expect', 'not', 'timeout_ms', 'manual', 'destructive', 'slow',
  'reboots', 'help', 'wait_ms', 'values', 'check', 'sim', 'live', 'then']);
const EXTRA = ['values', 'check', 'sim', 'wait_ms', 'live', 'then'];   // kept as-is (not edited in the table)

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

export function isLeaf(v) {
  if (v === null || v === undefined || typeof v !== 'object' || Array.isArray(v)) return true;
  return Object.keys(v).every((k) => SETTINGS.has(k));
}

const list = (v) => (v === undefined || v === null || v === '' ? [] : Array.isArray(v) ? v.map(String) : [String(v)]);
const JOIN = ' && ';

export function flatten(tree, path = []) {
  const rows = [];
  for (const [key, val] of Object.entries(tree || {})) {
    if (SETTINGS.has(key)) continue;
    if (!isLeaf(val)) { rows.push(...flatten(val, [...path, key])); continue; }
    const o = isObj(val) ? val : { expect: val };
    rows.push({
      id: Math.random().toString(36).slice(2),
      block: path.join('/'),
      name: key,
      send: o.send ?? '',
      expect: list(o.expect).join(JOIN),
      not: 'not' in o ? (list(o.not).length ? list(o.not).join(JOIN) : '-') : '',
      timeout_ms: o.timeout_ms ?? '',
      manual: !!o.manual,
      destructive: !!o.destructive,
      reboots: !!o.reboots,
      help: o.help ?? '',
      extra: Object.fromEntries(EXTRA.filter((k) => k in o).map((k) => [k, o[k]]))
    });
  }
  return rows;
}

function stripLeaves(tree) {
  const out = {};
  for (const [k, v] of Object.entries(tree || {})) {
    if (SETTINGS.has(k)) out[k] = v;
    else if (!isLeaf(v)) out[k] = stripLeaves(v);
  }
  return out;
}

function prune(tree) {          // only ever called on a tree with the leaves stripped out
  for (const [k, v] of Object.entries(tree)) {
    if (SETTINGS.has(k) || !isObj(v)) continue;
    prune(v);
    if (!Object.keys(v).length) delete tree[k];
  }
  return tree;
}

function leaf(r) {
  const o = {};
  const name = r.name.trim();
  if (r.send && r.send.trim() && r.send.trim() !== name) o.send = r.send.trim();
  const ex = r.expect.split(JOIN).map((s) => s.trim()).filter(Boolean);
  if (ex.length) o.expect = ex.length === 1 ? ex[0] : ex;
  if (r.not.trim() === '-') o.not = [];
  else if (r.not.trim()) {
    const n = r.not.split(JOIN).map((s) => s.trim()).filter(Boolean);
    o.not = n.length === 1 ? n[0] : n;
  }
  if (String(r.timeout_ms).trim()) o.timeout_ms = Number(r.timeout_ms);
  if (r.manual) o.manual = true;
  if (r.destructive) o.destructive = true;
  if (r.reboots) o.reboots = true;
  if (r.help && r.help.trim()) o.help = r.help.trim();
  Object.assign(o, r.extra || {});
  const keys = Object.keys(o);
  if (keys.length === 1 && keys[0] === 'expect' && typeof o.expect === 'string') return o.expect;   // shorthand
  return o;
}

export function rebuild(original, rows) {
  // keep blocks that still hold settings (e.g. `valves: {manual: true}`), drop empty ones,
  // then put every row back. Leaves are never pruned, so `openMEV: {}` survives.
  const tree = prune(stripLeaves(original));
  for (const r of rows) {
    const name = r.name.trim();
    if (!name) continue;
    let node = tree;
    for (const part of r.block.split('/').map((s) => s.trim()).filter(Boolean)) {
      if (!isObj(node[part])) node[part] = {};
      node = node[part];
    }
    node[name] = leaf(r);
  }
  return tree;
}
