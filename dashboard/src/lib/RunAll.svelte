<script>
  // Run every test. The three boxes decide whether gated tests are included (saved).
  import { app, save, cfgCopy, notify } from './store.svelte.js';
  import { api } from './api.js';

  let { onStart = () => {} } = $props();

  const run = $derived(app.st?.config?.run || { destructive: false, manual: false, slow: false });
  const GATES = [
    ['destructive', 'erases flash, resets the board'],
    ['manual', 'moves valves, sends CAN, changes rocket state'],
    ['slow', 'long-running tests']
  ];

  async function toggle(g) {
    await save({ run: { ...cfgCopy('run', {}), [g]: !run[g] } }, `Run all: ${g} ${run[g] ? 'off' : 'on'}`);
  }

  async function go() {
    const on = GATES.map(([g]) => g).filter((g) => run[g]);
    if (on.length && !confirm(`This also runs ${on.join(' and ')} tests. Continue?`)) return;
    try {
      await api.run({ patterns: [], all: true, ...run });
      onStart();
    } catch (e) { notify(e.message); }
  }
</script>

<div class="runall">
  {#if app.run.active}
    <button class="danger" onclick={() => api.stop()}>Stop</button>
    <progress max={app.run.total || 1} value={app.run.done}></progress>
    <span class="num">{app.run.done} / {app.run.total}</span>
  {:else}
    <button class="primary" onclick={go} disabled={!app.st?.connected}>Run all tests</button>
  {/if}
  <span class="muted">also include:</span>
  {#each GATES as [g, why]}
    <label class="row" title={why}><input type="checkbox" checked={run[g]} onchange={() => toggle(g)} disabled={app.run.active} />{g}</label>
  {/each}
</div>

<style>
  .runall { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .runall label { gap: 4px; }
  progress { width: 160px; height: 12px; }
</style>
