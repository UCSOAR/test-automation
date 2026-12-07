<script>
  // SoarOS ProfilerTask: every task's state, priority, CPU % and stack headroom ("profile").
  import { app } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import Chart from '../lib/Chart.svelte';
  import { COLORS } from '../lib/util.js';

  let rep = $state(null);
  let err = $state('');
  let busy = $state(false);
  let repeat = $state(false);
  let timer = null;
  let view = $state('table');          // table | graph
  let cpuHist = $state([]);            // [{t, values: {task: cpu %}}]
  let heapHist = $state([]);           // [{t, values: {free, lowest}}]
  const MAX_POINTS = 400;

  function record(r) {
    const t = r.t || Date.now() / 1000;
    const cpu = {};
    for (const x of r.tasks) if (x.task !== 'IDLE' && x.cpu !== null) cpu[x.task] = x.cpu;
    if (r.summary.idle !== null && r.summary.idle !== undefined) cpu.IDLE = r.summary.idle;
    cpuHist = [...cpuHist.slice(-(MAX_POINTS - 1)), { t, values: cpu }];
    heapHist = [...heapHist.slice(-(MAX_POINTS - 1)), { t, values: { free: r.summary.heap_free, lowest: r.summary.heap_min } }];
  }
  // tasks seen in any sample, busiest first; IDLE drawn but listed last
  const cpuChannels = $derived.by(() => {
    const peak = {};
    for (const row of cpuHist) for (const [k, v] of Object.entries(row.values)) peak[k] = Math.max(peak[k] ?? 0, v);
    return Object.keys(peak).sort((a, b) => (a === 'IDLE') - (b === 'IDLE') || peak[b] - peak[a]);
  });
  let hidden = $state(['IDLE']);
  const span = $derived(cpuHist.length > 1 ? Math.max(30, cpuHist.at(-1).t - cpuHist[0].t + 5) : 60);

  async function once() {
    if (busy || !app.st?.connected) return;
    busy = true;
    try {
      const r = await api.profile();
      if (r.ok) { rep = r; err = ''; record(r); } else { err = r.error; }
    } catch (e) { err = e.message; }
    busy = false;
  }
  $effect(() => {
    clearInterval(timer);
    if (repeat) timer = setInterval(once, 3000);
    return () => clearInterval(timer);
  });
  // Live profiler tables intercepted from the terminal stream update this view automatically.
  let lastInterceptT = 0;
  $effect(() => {
    const p = app.profiler;
    if (p && p.ok && p.t && p.t !== lastInterceptT) {
      lastInterceptT = p.t;
      rep = p;
      err = '';
      record(p);
    }
  });
  // Stop: no more repeats, and tell the board to stop printing the table
  // (also stops a "profile" typed in the terminal)
  let stopping = $state(false);
  async function stop() {
    repeat = false;
    stopping = true;
    try { await api.send('stop profiling'); err = ''; } catch (e) { err = e.message; }
    stopping = false;
  }
  const low = (t) => rep && t.stack_free < rep.stack_low;
</script>

<div class="page">
  <div class="bar">
    <button class="primary" onclick={once} disabled={busy || !app.st?.connected || app.run.active}>{busy ? 'Measuring' : 'Profile'}</button>
    <button onclick={stop} disabled={stopping || !app.st?.connected}>Stop</button>
    <label class="row"><input type="checkbox" bind:checked={repeat} />every 3 s</label>
    <span class="tabs" role="tablist">
      <button role="tab" class:on={view === 'table'} aria-selected={view === 'table'} onclick={() => (view = 'table')}>Table</button>
      <button role="tab" class:on={view === 'graph'} aria-selected={view === 'graph'} onclick={() => { view = 'graph'; repeat = true; }}>Graph</button>
    </span>
    {#if rep}
      <span class="grow"></span>
      {#if rep.summary.idle !== null && rep.summary.idle !== undefined}<span class="num">idle {rep.summary.idle}%</span>{/if}
      <span class="num">heap free {rep.summary.heap_free} B (lowest {rep.summary.heap_min} B)</span>
    {/if}
  </div>
  {#if err}<p class="bad">{err}</p>{/if}
  {#if rep && view === 'graph'}
    <div class="plot">
      <div class="phead"><b>CPU % per task</b>
        {#each cpuChannels as ch, i}
          <label class="leg"><input type="checkbox" checked={!hidden.includes(ch)}
            onchange={() => (hidden = hidden.includes(ch) ? hidden.filter((h) => h !== ch) : [...hidden, ch])} />
            <span class="sw" style:background={COLORS[i % COLORS.length]}></span>{ch}</label>
        {/each}
      </div>
      <Chart rows={cpuHist} channels={cpuChannels} {hidden} windowS={span} height={220} />
    </div>
    <div class="plot">
      <div class="phead"><b>Heap (bytes)</b>
        <span class="leg"><span class="sw" style:background={COLORS[0]}></span>free</span>
        <span class="leg"><span class="sw" style:background={COLORS[1]}></span>lowest ever</span>
      </div>
      <Chart rows={heapHist} channels={['free', 'lowest']} windowS={span} height={160} />
    </div>
    <p class="muted small">{cpuHist.length} sample{cpuHist.length === 1 ? '' : 's'}. New points every 3 s while "every 3 s" is ticked. CPU % is the share since the board started, as ProfilerTask reports it.</p>
  {:else if rep}
    <table>
      <thead><tr><th>Task</th><th>State</th><th class="r">Prio</th><th class="cpu">CPU</th><th class="r">Stack free</th></tr></thead>
      <tbody>
        {#each rep.tasks as t}
          <tr>
            <td class="mono">{t.task}</td>
            <td class="muted">{t.state}</td>
            <td class="num r">{t.prio}</td>
            <td class="cpu"><span class="barbg"><span class="barfg" style:width={Math.min(100, t.cpu ?? 0) + '%'}></span></span><span class="num">{t.cpu_text}</span></td>
            <td class="num r" class:bad={low(t)} title="{t.stack_words} words">{t.stack_free} B</td>
          </tr>
        {/each}
      </tbody>
    </table>
    <p class="muted small">CPU is the share of time since the board started. Stack free is the least stack each task has ever had left; under {rep.stack_low} B is red.</p>
  {/if}
</div>

<style>
  .page { display: grid; gap: 6px; }
  .bar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 6px 10px; background: var(--panel); border: 1px solid var(--line); }
  table { background: var(--panel); border: 1px solid var(--line); }
  .r { text-align: right; width: 90px; }
  .cpu { width: 260px; }
  .cpu .num { margin-left: 8px; }
  .barbg { display: inline-block; width: 160px; height: 8px; background: var(--panel-2); border: 1px solid var(--line); vertical-align: middle; }
  .barfg { display: block; height: 100%; background: var(--accent); }
  .bad { color: var(--bad); }
  .small { font-size: 12px; margin: 2px; }
  .tabs { display: inline-flex; margin-left: 8px; }
  .tabs button { border-radius: 0; padding: 2px 10px; }
  .tabs button + button { border-left: 0; }
  .tabs button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
  .plot { background: var(--panel); border: 1px solid var(--line); padding: 6px 8px; }
  .phead { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: center; font-size: 12px; margin-bottom: 4px; }
  .leg { display: inline-flex; gap: 4px; align-items: center; font-family: var(--mono); }
  .sw { width: 10px; height: 2px; display: inline-block; }
  p { margin: 4px 2px; }
</style>
