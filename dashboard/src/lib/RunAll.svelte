<script>
  // The one button: run every test. What "every" includes is set here and saved.
  import { app, save, cfgCopy, notify } from './store.svelte.js';
  import { api } from './api.js';

  let { onStart = () => {}, big = false } = $props();
  let open = $state(false);

  const run = $derived(app.st?.config?.run || { destructive: false, manual: false, slow: false });
  const gated = $derived(['destructive', 'manual', 'slow'].filter((g) => run[g]));

  async function toggle(g) {
    const r = { ...cfgCopy('run', {}), [g]: !run[g] };
    await save({ run: r }, `Run all: ${g} ${r[g] ? 'included' : 'skipped'}`);
  }

  async function go() {
    if (gated.length && !confirm(`Run all tests, including ${gated.join(' + ')} ones?\n\n` +
        'destructive = erases flash / resets the board\nmanual = moves valves, sends CAN, changes rocket state\n' +
        'slow = long tests')) return;
    try {
      await api.run({ patterns: [], all: true, ...run });
      onStart();
    } catch (e) { notify(e.message); }
  }
  const pct = $derived(app.run.total ? Math.round((100 * app.run.done) / app.run.total) : 0);
</script>

<div class="runall" class:bigmode={big}>
  {#if app.run.active}
    <div class="prog" title="{app.run.done}/{app.run.total}"><div style:width={pct + '%'}></div></div>
    <span class="num">{app.run.done}/{app.run.total}</span>
    <button class="danger" onclick={() => api.stop()}>■ Stop</button>
  {:else}
    <button class="primary big" class:huge={big} onclick={go} disabled={!app.st?.connected}>▶ Run all tests</button>
    {#if app.run.counts}
      <span class="pill {app.run.counts.FAIL ? 'FAIL' : 'PASS'}">{app.run.counts.PASS} ✓ {app.run.counts.FAIL} ✗ {app.run.counts.SKIP} skip</span>
    {/if}
  {/if}
  <div class="opts">
    <button class="ghost" onclick={() => (open = !open)} aria-expanded={open} title="what Run all includes">
      {gated.length ? '+ ' + gated.join(', ') : 'safe only'} ▾
    </button>
    {#if open}
      <div class="menu panel" class:center={big} role="dialog" aria-label="Run all options">
        <div class="muted small">“Run all tests” also includes:</div>
        <label class="row"><input type="checkbox" checked={run.destructive} onchange={() => toggle('destructive')} />
          destructive <span class="muted">erase flash, reset</span></label>
        <label class="row"><input type="checkbox" checked={run.manual} onchange={() => toggle('manual')} />
          manual <span class="muted">valves, CAN, rocket state</span></label>
        <label class="row"><input type="checkbox" checked={run.slow} onchange={() => toggle('slow')} />
          slow <span class="muted">long tests</span></label>
        <div class="muted small">Saved to soartest.dashboard.yaml. Pick single tests on the Tests tab.</div>
      </div>
    {/if}
  </div>
</div>

<style>
  .runall { display: flex; gap: 8px; align-items: center; position: relative; }
  .bigmode { flex-direction: column; gap: 10px; }
  .huge { font-size: 20px; padding: 14px 40px; border-radius: 12px; }
  .bigmode .prog { width: 320px; height: 12px; }
  .big { font-size: 15px; padding: 7px 16px; font-weight: 600; }
  .prog { width: 140px; height: 8px; background: var(--panel-2); border-radius: 4px; overflow: hidden; border: 1px solid var(--line); }
  .prog div { height: 100%; background: var(--accent); transition: width .2s; }
  .ghost { background: transparent; font-size: 12.5px; }
  .opts { position: relative; }
  .menu { position: absolute; right: 0; top: 110%; z-index: 30; display: grid; gap: 6px; min-width: 300px; padding: 10px 12px; }
  .small { font-size: 12px; }
  .menu.center { right: auto; left: 50%; transform: translateX(-50%); text-align: left; }
</style>
