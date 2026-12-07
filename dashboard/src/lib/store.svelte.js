// Shared app state, fed by /api/state and the /api/events stream.
import { api } from './api.js';

// ---- Performance model ---------------------------------------------------
// Readings and UART lines arrive dozens of times a second. They go into plain
// (non-reactive) ring buffers, and the UI is told to redraw at most 8 times a
// second via `app.tick`. Components read the buffers through the accessor
// functions below, which return small fresh slices, so nothing big is ever
// wrapped in a reactive proxy or copied per event.
const MAX_LINES = 3000;
const MAX_LOG = 5000;
const FRAME_MS = 125;

const buf = { readings: new Map(), log: [], lines: [], frames: [], exchanges: [] };
let lineUid = 0;

export const app = $state({
  st: null,            // last /api/state
  live: null,          // event stream: null = not tried yet, false = lost (server down)
  tick: 0,             // bumped (throttled) when buffers change
  raw: false,          // also stream the runner's @-protocol lines
  results: {},         // case name -> {status, msg, ms, values, expect}
  run: { active: false, total: 0, done: 0, counts: null },
  toast: '',
  link: null,          // UART throughput {tx_bps, rx_bps, baud, tx_pct, rx_pct, ...}
  profiler: null,      // latest intercepted SoarOS ProfilerTask report from terminal/UART
  tags: []             // tagged commands / results for the current session
});

let pending = false;
function bump() {
  if (pending) return;
  pending = true;
  setTimeout(() => { pending = false; app.tick++; }, FRAME_MS);
}

function pushCapped(arr, item, cap) {
  arr.push(item);
  if (arr.length > cap + 500) arr.splice(0, arr.length - cap);   // trim in chunks, not per item
}

/** Last `n` readings of one sensor (fresh array, safe to keep). */
export function readings(dev, n = Infinity) {
  app.tick;
  const a = buf.readings.get(dev) || [];
  return n >= a.length ? a.slice() : a.slice(a.length - n);
}
/** Last `n` readings of every sensor, oldest first. */
export function readingLog(n = Infinity) {
  app.tick;
  return n >= buf.log.length ? buf.log.slice() : buf.log.slice(buf.log.length - n);
}
export function readingCount() { app.tick; return buf.log.length; }
/** Last `n` UART lines. */
export function uartLines(n = Infinity) {
  app.tick;
  return n >= buf.lines.length ? buf.lines.slice() : buf.lines.slice(buf.lines.length - n);
}
export function uartCount() { app.tick; return buf.lines.length; }
export function clearLines() { buf.lines.length = 0; app.tick++; }
/** Protocol-UART frames (both directions), oldest first. */
export function protoFrames(n = Infinity) {
  app.tick;
  return n >= buf.frames.length ? buf.frames.slice() : buf.frames.slice(buf.frames.length - n);
}
/** Proto terminal exchanges, newest first. */
export function protoExchanges() { app.tick; return buf.exchanges.slice().reverse(); }
export function clearProto() { buf.frames.length = 0; buf.exchanges.length = 0; app.tick++; }
export function seedFrames(list) { if (!buf.frames.length && list?.length) { buf.frames.push(...list); bump(); } }

let refreshTimer = null;
function refreshSoon() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 150);
}

export async function refresh() {
  try {
    app.st = await api.state();
    histLimit = app.st?.config?.dashboard?.history || 600;
    app.run.active = app.st.running;
    if (Array.isArray(app.st.tags)) app.tags = app.st.tags;
    for (const r of app.st.last_results || []) {
      if (!app.results[r.name]) app.results[r.name] = r;
    }
  } catch (e) {
    app.st = null;
  }
}

export async function loadHistory(dev) {
  try {
    const rows = await api.readings(dev);
    if (rows.length && !(buf.readings.get(dev) || []).length) { buf.readings.set(dev, rows); bump(); }
  } catch { /* backend not up yet */ }
}

let histLimit = 600;
function historyLimit() { return histLimit; }

function onEvent(ev) {
  switch (ev.type) {
    case 'reading': {
      if (!buf.readings.has(ev.dev)) buf.readings.set(ev.dev, []);
      pushCapped(buf.readings.get(ev.dev), ev, historyLimit());
      pushCapped(buf.log, ev, MAX_LOG);
      bump();
      break;
    }
    case 'line':
      ev._uid = ++lineUid;
      pushCapped(buf.lines, ev, MAX_LINES);
      bump();
      break;
    case 'link':
      app.link = ev;
      break;
    case 'profiler':
      app.profiler = ev;
      break;
    case 'tag':
      app.tags = [...app.tags, ev].slice(-500);
      break;
    case 'frame':
      pushCapped(buf.frames, ev, 1000);
      bump();
      break;
    case 'exchange':
      pushCapped(buf.exchanges, ev, 100);
      bump();
      break;
    case 'test':
      app.results[ev.name] = ev;
      if (ev.status !== 'RUNNING') app.run.done += 1;
      break;
    case 'run':
      if (ev.phase === 'start') {
        app.run = { active: true, total: ev.total, done: 0, counts: null };
      } else {
        app.run.active = false;
        app.run.counts = ev.counts;
        notify(ev.stopped ? 'Run stopped' : `Run finished: ${ev.counts.PASS} passed, ${ev.counts.FAIL} failed, ${ev.counts.SKIP} skipped`);
        refreshSoon();
      }
      break;
    case 'state':
      refreshSoon();
      break;
  }
}

let es = null;
export function connectEvents() {
  if (es) es.close();
  es = new EventSource(app.raw ? '/api/events?raw=1' : '/api/events');
  es.onopen = () => { app.live = true; refresh(); };
  es.onerror = () => { app.live = false; };       // EventSource retries by itself
  es.onmessage = (m) => {
    try { onEvent(JSON.parse(m.data)); } catch { /* ignore malformed */ }
  };
}

let toastTimer = null;
export function notify(msg) {
  app.toast = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (app.toast = ''), 4000);
}

// Save config sections; backend reloads and broadcasts `state`.
export async function save(sections, what = 'Saved') {
  try {
    const r = await api.saveConfig(sections);
    notify(`${what} → ${r.saved_to.split(/[\\/]/).pop()}`);
    await refresh();
    return true;
  } catch (e) {
    notify(`Not saved: ${e.message}`);
    return false;
  }
}

// Current config with safe defaults, as plain (non-proxy) copies for editing.
export function cfgCopy(key, fallback) {
  const v = app.st?.config?.[key];
  return v === undefined || v === null ? fallback : JSON.parse(JSON.stringify(v));
}

export function sensors() {
  return (app.st?.devices || []).filter((d) => d.cls === 'sensor');
}
