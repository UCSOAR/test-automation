<script>
  import { app, notify, uartLines, uartCount, clearLines, connectEvents } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { clock, downloadText } from '../lib/util.js';
  import QuickTests from '../lib/QuickTests.svelte';

  let line = $state('');
  let filter = $state('');
  let showRaw = $state(app.raw);
  let follow = $state(true);
  let history = [];
  let hpos = -1;
  let box = $state();

  // Render at most the last 400 matching lines; the full history stays in the buffer / export.
  const shown = $derived.by(() => {
    const f = filter.trim().toLowerCase();
    const src = uartLines(f ? 3000 : 400);
    return (f ? src.filter((l) => l.text.toLowerCase().includes(f)) : src).slice(-400);
  });
  function toggleRaw() {
    app.raw = showRaw;              // the server only streams runner traffic when asked
    connectEvents();
  }

  $effect(() => {
    shown.length;                         // re-run when lines arrive
    if (follow && box) queueMicrotask(() => (box.scrollTop = box.scrollHeight));
  });

  async function send(text = line) {
    const t = text.trim();
    if (!t) return;
    try {
      await api.send(t);
      history = [t, ...history.filter((h) => h !== t)].slice(0, 50);
      hpos = -1;
      if (text === line) line = '';
    } catch (e) { notify(e.message); }
  }

  function keys(e) {
    if (e.key === 'Enter') { e.preventDefault(); send(); }
    else if (e.key === 'ArrowUp' && history.length) { e.preventDefault(); hpos = Math.min(hpos + 1, history.length - 1); line = history[hpos]; }
    else if (e.key === 'ArrowDown') { e.preventDefault(); hpos = Math.max(hpos - 1, -1); line = hpos < 0 ? '' : history[hpos]; }
  }

  function exportLog() {
    const text = uartLines().map((l) => `${new Date(l.t * 1000).toISOString()} ${l.dir} ${l.text}`).join('\n');
    downloadText(`uart_${Date.now()}.log`, text);
  }

  const quick = ['help', 'devices', 'list', 'imu.read', 'baro.read', 'run uart', 'run flash', 'nor.id', 'sysinfo', 'openMEV', 'closeMEV'];
</script>

<div class="page">
  <section class="panel">
    <div class="row">
      <h2>Terminal</h2>
      <span class="muted">every line is also saved in <code>{app.st?.log_file?.split(/[\\/]/).slice(-2).join('/') || 'debug_log/'}</code></span>
      <span class="grow"></span>
      <input placeholder="filter" bind:value={filter} aria-label="Filter lines" />
      <label class="row"><input type="checkbox" bind:checked={showRaw} onchange={toggleRaw} />show runner traffic</label>
      <label class="row"><input type="checkbox" bind:checked={follow} />follow</label>
      <button onclick={clearLines}>Clear</button>
      <button onclick={exportLog} disabled={!uartCount()}>Export</button>
    </div>
    <div style="margin-top:8px"><QuickTests compact /></div>
  </section>

  <div class="term" bind:this={box} role="log" aria-live="off">
    {#each shown as l}
      <div class="ln {l.dir === '>' ? 'tx' : 'rx'}" class:pass={l.text.includes(' PASS ')} class:fail={l.text.includes(' FAIL ') || l.text.includes(' ERROR ')}>
        <span class="t">{clock(l.t)}</span><span class="d">{l.dir}</span><span class="x">{l.text}</span>
      </div>
    {:else}
      <div class="muted">Nothing yet. Type a command below, e.g. <code>help</code> or <code>imu.read</code>.</div>
    {/each}
  </div>

  <div class="row">
    <span class="prompt mono">&gt;</span>
    <input class="grow mono" bind:value={line} onkeydown={keys} placeholder="type a command and press Enter (↑ for history)"
           aria-label="Command" disabled={!app.st?.connected} />
    <button class="primary" onclick={() => send()} disabled={!app.st?.connected}>Send</button>
  </div>
  <div class="row">
    {#each quick as q}<button class="mono" onclick={() => send(q)} disabled={!app.st?.connected}>{q}</button>{/each}
  </div>
</div>

<style>
  .page { display: grid; gap: 12px; }
  .term {
    background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px;
    height: min(62vh, 640px); overflow: auto; font: 12.5px/1.45 var(--mono);
  }
  .ln { display: grid; grid-template-columns: 96px 16px 1fr; gap: 6px; white-space: pre-wrap; word-break: break-word; }
  .t { color: var(--muted); }
  .tx .d, .tx .x { color: var(--accent); }
  .rx .d { color: var(--muted); }
  .pass .x { color: var(--ok); }
  .fail .x { color: var(--bad); }
  .prompt { color: var(--accent); font-weight: 700; }
</style>
