// Pure helpers for the expanded browser terminal:
// SOAR telemetry colorization, LCP+Tab completion, deduplicated history,
// fzf-style fuzzy matching, and hex/struct decoding.

const ANSI_RE = /\x1b\[[0-9;]*[A-Za-z]/g;

// Single-pass tokenizer matching UART-SerialTerminal's SOAR telemetry rules.
const TOKEN_RE =
  /\b(ERR_[A-Z0-9_]+|HAL_ERROR|HAL_TIMEOUT|FAILED|FAIL|CRITICAL)\b|\b(WARNING|WARN|HAL_BUSY)\b|\b(HAL_OK|SUCCESS|PASS|OK)\b|\b(0x[0-9a-fA-F]+)\b/g;

export function stripAnsi(text) {
  return String(text ?? '').replace(ANSI_RE, '');
}

export function tokenizeTelemetry(text) {
  const clean = stripAnsi(text);
  if (!clean) return [{ type: 'plain', text: '' }];
  const out = [];
  let last = 0;
  TOKEN_RE.lastIndex = 0;
  let m;
  while ((m = TOKEN_RE.exec(clean)) !== null) {
    if (m.index > last) out.push({ type: 'plain', text: clean.slice(last, m.index) });
    const type = m[1] ? 'err' : m[2] ? 'warn' : m[3] ? 'ok' : 'hex';
    out.push({ type, text: m[0] });
    last = TOKEN_RE.lastIndex;
  }
  if (last < clean.length) out.push({ type: 'plain', text: clean.slice(last) });
  return out;
}

export function longestCommonPrefix(list) {
  if (!list || !list.length) return '';
  let prefix = list[0];
  for (let i = 1; i < list.length; i++) {
    const s = list[i];
    let j = 0;
    while (j < prefix.length && j < s.length && prefix[j] === s[j]) j++;
    prefix = prefix.slice(0, j);
    if (!prefix) break;
  }
  return prefix;
}

/**
 * Tab completion:
 * 1. If there is an active cycleState and input matches the last cycled value (or LCP),
 *    advance to the next candidate.
 * 2. Otherwise compute prefix matches:
 *    - 0 matches: unchanged
 *    - 1 match: complete directly
 *    - >1 matches: if LCP is longer than input, complete to LCP (branching point)
 *      and arm cycleState at index -1 so the next Tab selects match[0];
 *      if input is already at LCP, select match[0] immediately.
 */
export function tabComplete(input, commands, cycleState) {
  const cur = String(input ?? '');
  if (!cur) return { value: cur, matches: [], cycleState: null };

  if (
    cycleState &&
    cycleState.matches.length > 1 &&
    (cur === cycleState.lcp || cur === cycleState.matches[cycleState.index])
  ) {
    const nextIdx = (cycleState.index + 1) % cycleState.matches.length;
    return {
      value: cycleState.matches[nextIdx],
      matches: cycleState.matches,
      cycleState: { ...cycleState, index: nextIdx },
    };
  }

  const matches = (commands || []).filter((c) => c.startsWith(cur)).sort();
  if (!matches.length) return { value: cur, matches: [], cycleState: null };
  if (matches.length === 1) return { value: matches[0], matches, cycleState: null };

  const lcp = longestCommonPrefix(matches);
  if (lcp.length > cur.length) {
    return {
      value: lcp,
      matches,
      cycleState: { prefix: cur, lcp, matches, index: -1 },
    };
  }
  return {
    value: matches[0],
    matches,
    cycleState: { prefix: cur, lcp, matches, index: 0 },
  };
}

/**
 * Push a command to history (newest-first), collapsing consecutive identical commands only.
 */
export function pushHistory(history, cmd, cap = 500) {
  const t = String(cmd ?? '').trim();
  if (!t) return history;
  if (history.length && history[0] === t) return history;
  return [t, ...history].slice(0, cap);
}

/**
 * fzf-style subsequence fuzzy scoring with character match indices.
 */
export function fuzzyScore(query, target) {
  const q = String(query ?? '').trim().toLowerCase();
  const s = String(target ?? '');
  if (!q) return { score: 0, indices: [] };
  const low = s.toLowerCase();
  let qi = 0;
  let score = 0;
  let prev = -2;
  const indices = [];
  for (let i = 0; i < low.length && qi < q.length; i++) {
    if (low[i] === q[qi]) {
      indices.push(i);
      score += 10;
      if (i === prev + 1) score += 15; // consecutive run bonus
      if (i === 0 || /[\s_.:/-]/.test(low[i - 1])) score += 12; // word-boundary bonus
      if (prev >= 0 && i > prev + 1) score -= Math.min(8, i - prev - 1); // gap penalty
      prev = i;
      qi++;
    }
  }
  if (qi < q.length) return null;
  score -= Math.min(20, s.length - q.length); // slight preference for shorter matches
  return { score, indices };
}

export function fuzzyFilter(query, items) {
  const q = String(query ?? '').trim();
  if (!q) {
    return (items || []).map((item) => ({ item, score: 0, indices: [] }));
  }
  const scored = [];
  for (const item of items || []) {
    const r = fuzzyScore(q, item);
    if (r) scored.push({ item, score: r.score, indices: r.indices });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored;
}

/**
 * Parse hex input (e.g. "0x34 0x12 FF", "deadbeef", "01,02,03") into Uint8Array.
 */
export function parseHexBytes(input) {
  const raw = String(input ?? '').trim();
  if (!raw) return { bytes: new Uint8Array(0), error: '' };
  // Strip 0x prefixes and separators (spaces, commas, colons, hyphens)
  const tokens = raw.split(/[\s,:-]+/).filter(Boolean);
  let hex = '';
  for (const tok of tokens) {
    const stripped = tok.replace(/^0[xX]/, '');
    if (!/^[0-9a-fA-F]+$/.test(stripped)) {
      return { bytes: null, error: `Invalid hex token: "${tok}"` };
    }
    if (tokens.length > 1 && stripped.length === 1) {
      hex += '0' + stripped;
    } else {
      hex += stripped;
    }
  }
  if (hex.length % 2 !== 0) {
    return { bytes: null, error: `Odd number of hex digits (${hex.length})` };
  }
  const bytes = new Uint8Array(hex.length / 2);
  for (let i = 0; i < bytes.length; i++) {
    bytes[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return { bytes, error: '' };
}

export function decodePrimitives(bytes, littleEndian = true) {
  if (!bytes || !bytes.length) {
    return { len: 0, u8: null, i8: null, u16: null, i16: null, u32: null, i32: null, f32: null, ascii: '', bits: [] };
  }
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const ascii = Array.from(bytes)
    .map((b) => (b >= 32 && b <= 126 ? String.fromCharCode(b) : '.'))
    .join('');
  const bits = Array.from(bytes).map((b) => b.toString(2).padStart(8, '0'));
  return {
    len: bytes.length,
    u8: dv.getUint8(0),
    i8: dv.getInt8(0),
    u16: bytes.length >= 2 ? dv.getUint16(0, littleEndian) : null,
    i16: bytes.length >= 2 ? dv.getInt16(0, littleEndian) : null,
    u32: bytes.length >= 4 ? dv.getUint32(0, littleEndian) : null,
    i32: bytes.length >= 4 ? dv.getInt32(0, littleEndian) : null,
    f32: bytes.length >= 4 ? Number(dv.getFloat32(0, littleEndian).toPrecision(7)) : null,
    ascii,
    bits,
  };
}

const STRUCT_SPECS = {
  b: { size: 1, read: (dv, o) => dv.getInt8(o) },
  B: { size: 1, read: (dv, o) => dv.getUint8(o) },
  h: { size: 2, read: (dv, o, le) => dv.getInt16(o, le) },
  H: { size: 2, read: (dv, o, le) => dv.getUint16(o, le) },
  i: { size: 4, read: (dv, o, le) => dv.getInt32(o, le) },
  I: { size: 4, read: (dv, o, le) => dv.getUint32(o, le) },
  f: { size: 4, read: (dv, o, le) => Number(dv.getFloat32(o, le).toPrecision(7)) },
  d: { size: 8, read: (dv, o, le) => Number(dv.getFloat64(o, le).toPrecision(10)) },
};

/**
 * Decode bytes with a Python-struct-style format string (e.g. "<HffB", ">2H", "<4s").
 */
export function decodeStruct(bytes, fmt) {
  const s = String(fmt ?? '').trim();
  if (!s) return { fields: [], error: '' };
  if (!bytes) return { fields: [], error: 'No valid bytes to decode' };

  let le = true;
  let pos = 0;
  if (s[0] === '<') { le = true; pos = 1; }
  else if (s[0] === '>' || s[0] === '!') { le = false; pos = 1; }
  else if (s[0] === '=') { le = true; pos = 1; }

  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const fields = [];
  let offset = 0;

  while (pos < s.length) {
    if (/\s/.test(s[pos])) { pos++; continue; }
    let countStr = '';
    while (pos < s.length && /\d/.test(s[pos])) countStr += s[pos++];
    if (pos >= s.length) return { fields: [], error: `Trailing count "${countStr}" with no format code` };
    const code = s[pos++];
    const count = countStr ? parseInt(countStr, 10) : 1;

    if (code === 's') {
      if (offset + count > bytes.length) {
        return { fields, error: `Need ${offset + count} bytes for ${count}s, only have ${bytes.length}` };
      }
      const slice = bytes.slice(offset, offset + count);
      const val = Array.from(slice).map((b) => (b >= 32 && b <= 126 ? String.fromCharCode(b) : '.')).join('');
      fields.push({ spec: `${count}s`, offset, value: val });
      offset += count;
      continue;
    }

    if (code === 'x') {
      if (offset + count > bytes.length) {
        return { fields, error: `Need ${offset + count} bytes for ${count}x, only have ${bytes.length}` };
      }
      offset += count;
      continue;
    }

    const spec = STRUCT_SPECS[code];
    if (!spec) return { fields: [], error: `Unknown format specifier "${code}" (use bBhHiIfdsx)` };
    for (let k = 0; k < count; k++) {
      if (offset + spec.size > bytes.length) {
        return { fields, error: `Need ${offset + spec.size} bytes for "${code}", only have ${bytes.length}` };
      }
      fields.push({ spec: code, offset, value: spec.read(dv, offset, le) });
      offset += spec.size;
    }
  }
  return { fields, error: '' };
}
