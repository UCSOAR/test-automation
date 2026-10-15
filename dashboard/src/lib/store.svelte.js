// Shared app state, fed by /api/state and the /api/events stream.
import { api } from './api.js';

const MAX_LINES = 3000;
const MAX_LOG = 2000;

export const app = $state({
  st: null,            // last /api/state
  live: false,         // event stream connected
  readings: {},        // dev -> [{t, status, values}]   (chart history)
  log: [],             // all readings, newest last       (readings log)
  lines: [],           // UART lines {t, dir, text}
  results: {},         // case name -> {status, msg, ms, values, expect}
  run: { active: false, total: 0, done: 0, counts: null },
  toast: ''
});

let refreshTimer = null;
function refreshSoon() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 150);
}

export async function refresh() {
  try {
    app.st = await api.state();
    app.run.active = app.st.running;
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
    if (rows.length) app.readings[dev] = rows;
  } catch { /* backend not up yet */ }
}

function historyLimit() {
  return app.st?.config?.dashboard?.history || 600;
}

function onEvent(ev) {
  switch (ev.type) {
    case 'reading': {
      const arr = app.readings[ev.dev] || [];
      const lim = historyLimit();
      app.readings[ev.dev] = arr.length >= lim ? [...arr.slice(arr.length - lim + 1), ev] : [...arr, ev];
      app.log = app.log.length >= MAX_LOG ? [...app.log.slice(-MAX_LOG + 1), ev] : [...app.log, ev];
      break;
    }
    case 'line':
      app.lines = app.lines.length >= MAX_LINES ? [...app.lines.slice(-MAX_LINES + 1), ev] : [...app.lines, ev];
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
  es = new EventSource('/api/events');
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
