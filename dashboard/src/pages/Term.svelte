<script>
  // Plain serial terminal: what the board prints, and a line to type into.
  import { app, notify, uartLines, clearLines } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { clock } from '../lib/util.js';

  let line = $state('');
  let box = $state();
  let history = [];
  let hpos = -1;

  const shown = $derived(uartLines(500));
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
  <div class="in">
    <input class="mono" bind:value={line} onkeydown={keys} placeholder="command" aria-label="Command" disabled={!app.st?.connected} />
    <button onclick={send} disabled={!app.st?.connected}>Send</button>
    <button onclick={clearLines}>Clear</button>
  </div>
</div>

<style>
  .page { display: grid; gap: 6px; }
  .term { background: var(--panel); border: 1px solid var(--line); padding: 6px 8px; height: calc(100vh - 170px);
    min-height: 300px; overflow: auto; font: 12.5px/1.4 var(--mono); }
  .ln { display: grid; grid-template-columns: 96px 1fr; white-space: pre-wrap; word-break: break-word; }
  .t { color: var(--muted); }
  .tx { color: var(--accent); }
  .in { display: flex; gap: 6px; }
  .in input { flex: 1; }
</style>
