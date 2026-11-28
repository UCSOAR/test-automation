<script>
  // Plain serial terminal: what the board prints, and a line to type into.
  import { app, notify, uartLines, uartCount, clearLines } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { clock, downloadText } from '../lib/util.js';

  let line = $state('');
  let box = $state();
  let history = [];
  let hpos = -1;

  // Pause freezes what is shown; lines keep arriving (and are still logged and saved).
  let paused = $state(false);
  let frozen = $state([]);
  let pausedAt = 0;
  const live = $derived(uartLines(500));
  const shown = $derived(paused ? frozen : live);
  const newSincePause = $derived(paused ? uartLines(3000).filter((l) => l.t > pausedAt).length : 0);
  function togglePause() {
    if (!paused) { frozen = live; pausedAt = live.length ? live[live.length - 1].t : Date.now() / 1000; }
    paused = !paused;
  }

  const ANSI = /\x1b\[[0-9;]*[A-Za-z]/g;
  const pad = (n, w = 2) => String(n).padStart(w, '0');
  function stamp(t) {
    const d = new Date(t * 1000);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
      `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
  }
  const csvCell = (v) => `"${String(v).replace(/"/g, '""')}"`;
  function saveCsv() {
    const lines = uartLines();
    if (!lines.length) { notify('Nothing to save yet'); return; }
    const rows = ['time,direction,text', ...lines.map((l) =>
      [stamp(l.t), l.dir === '>' ? 'sent' : 'received', l.text.replace(ANSI, '')].map(csvCell).join(','))];
    const now = stamp(Date.now() / 1000).replace(/[: ]/g, '-').replace(/\.\d+$/, '');
    downloadText(`terminal_${now}.csv`, rows.join('\r\n') + '\r\n', 'text/csv');
    notify(`Saved ${lines.length} lines`);
  }

  $effect(() => {
    shown.length;
    if (box && box.scrollHeight - box.scrollTop - box.clientHeight < 80) queueMicrotask(() => (box.scrollTop = box.scrollHeight));
  });

  async function send() {
    const t = line.trim();
    if (!t) return;
    try {
      await api.send(t);
      history = [t, ...history.filter((h) => h !== t)].slice(0, 50);
      hpos = -1;
      line = '';
    } catch (e) { notify(e.message); }
  }
  function keys(e) {
    if (e.key === 'Enter') { e.preventDefault(); send(); }
    else if (e.key === 'ArrowUp' && history.length) { e.preventDefault(); hpos = Math.min(hpos + 1, history.length - 1); line = history[hpos]; }
    else if (e.key === 'ArrowDown') { e.preventDefault(); hpos = Math.max(hpos - 1, -1); line = hpos < 0 ? '' : history[hpos]; }
  }
</script>

<div class="page">
  <div class="term" bind:this={box}>
    {#each shown as l}
      <div class="ln" class:tx={l.dir === '>'}><span class="t">{clock(l.t)}</span><span>{l.dir} {l.text}</span></div>
    {/each}
  </div>
  {#if app.link}
    {@const L = app.link}
    <div class="rate num" class:hot={(L.rx_pct ?? 0) > 80 || (L.tx_pct ?? 0) > 80}
         title="bytes per second over the last 2 s; 8N1 = 10 bits per byte">
      TX {L.tx_bps} B/s{#if L.tx_pct !== null} ({L.tx_pct}%){/if} · RX {L.rx_bps} B/s{#if L.rx_pct !== null} ({L.rx_pct}%){/if}
      {#if L.baud} of {L.baud} baud ({L.capacity_bps} B/s) · {L.tx_gap_ms} ms between commands{:else} · simulator{/if}
      · {L.tx_lines} sent, {L.rx_lines} received
    </div>
  {/if}
  <div class="in">
    <input class="mono" bind:value={line} onkeydown={keys} placeholder="command" aria-label="Command" disabled={!app.st?.connected} />
    <button onclick={send} disabled={!app.st?.connected}>Send</button>
    <button onclick={togglePause} class:primary={paused}>{paused ? `Resume (${newSincePause} new)` : 'Pause'}</button>
    <button onclick={saveCsv} disabled={!uartCount()}>Save CSV</button>
    <button onclick={() => { clearLines(); frozen = []; }}>Clear</button>
  </div>
</div>

<style>
  .page { display: grid; gap: 6px; }
  .term { background: var(--panel); border: 1px solid var(--line); padding: 6px 8px; height: 340px; overflow: auto; font: 12.5px/1.4 var(--mono); }
  .ln { display: grid; grid-template-columns: 96px 1fr; white-space: pre-wrap; word-break: break-word; }
  .t { color: var(--muted); }
  .tx { color: var(--accent); }
  .in { display: flex; gap: 6px; }
  .rate { font-size: 12px; color: var(--muted); }
  .rate.hot { color: var(--bad); }
  .in input { flex: 1; }
</style>
