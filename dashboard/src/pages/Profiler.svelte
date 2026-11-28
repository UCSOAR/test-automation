<script>
  // SoarOS ProfilerTask: every task's state, priority, CPU % and stack headroom ("profile").
  import { app } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';

  let rep = $state(null);
  let err = $state('');
  let busy = $state(false);
  let repeat = $state(false);
  let timer = null;

  async function once() {
    if (busy || !app.st?.connected) return;
    busy = true;
    try {
      const r = await api.profile();
      if (r.ok) { rep = r; err = ''; } else { err = r.error; }
    } catch (e) { err = e.message; }
    busy = false;
  }
  $effect(() => {
    clearInterval(timer);
    if (repeat) timer = setInterval(once, 3000);
    return () => clearInterval(timer);
  });
  const low = (t) => rep && t.stack_free < rep.stack_low;
</script>

<div class="page">
  <div class="bar">
    <button class="primary" onclick={once} disabled={busy || !app.st?.connected || app.run.active}>{busy ? 'Measuring' : 'Profile'}</button>
    <label class="row"><input type="checkbox" bind:checked={repeat} />every 3 s</label>
    {#if rep}
      <span class="grow"></span>
      {#if rep.summary.idle !== null && rep.summary.idle !== undefined}<span class="num">idle {rep.summary.idle}%</span>{/if}
      <span class="num">heap free {rep.summary.heap_free} B (lowest {rep.summary.heap_min} B)</span>
    {/if}
  </div>
  {#if err}<p class="bad">{err}</p>{/if}
  {#if rep}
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
  p { margin: 4px 2px; }
</style>
