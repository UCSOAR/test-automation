<script>
  // Live sensor plots. One button to start/stop; one chart per sensor.
  import { app, sensors, readings, loadHistory } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import Chart from '../lib/Chart.svelte';
  import { COLORS, fmt } from '../lib/util.js';

  const poll = $derived(app.st?.poll || { enabled: false, devices: [] });
  const list = $derived(sensors());
  $effect(() => { for (const d of list) loadHistory(d.name); });

  const view = $derived(Object.fromEntries(list.map((d) => {
    const rows = readings(d.name, 600).filter((r) => r.values && Object.keys(r.values).length);
    const last = rows.at(-1);
    return [d.name, { rows, last, channels: last ? Object.keys(last.values) : [] }];
  })));
</script>

<div class="page">
  <div class="bar">
    {#if poll.enabled}
      <button onclick={() => api.poll({ enabled: false })}>Stop</button>
      <span class="muted">reading {poll.devices.length} sensor{poll.devices.length === 1 ? '' : 's'}</span>
    {:else}
      <button class="primary" onclick={() => api.poll({ enabled: true })} disabled={!app.st?.connected || !list.length}>Start</button>
    {/if}
  </div>

  {#if !list.length}
    <p class="muted">{app.st?.connected ? 'This board reports no sensors.' : 'No board connected.'}</p>
  {/if}

  <div class="grid">
    {#each list as d (d.name)}
      {@const v = view[d.name]}
      <div class="plot">
        <div class="head">
          <b>{d.name}</b>
          {#each v.channels as ch, i}
            <span class="val"><span class="sw" style:background={COLORS[i % COLORS.length]}></span>{ch} <span class="num">{fmt(v.last.values[ch])}</span></span>
          {/each}
          {#if v.last && v.last.status !== 'PASS'}<span class="pill FAIL">{v.last.msg || v.last.status}</span>{/if}
        </div>
        <Chart rows={v.rows} channels={v.channels} windowS={60} height={180} />
      </div>
    {/each}
  </div>
</div>

<style>
  .page { display: grid; gap: 8px; }
  .bar { display: flex; gap: 10px; align-items: center; padding: 6px 10px; background: var(--panel); border: 1px solid var(--line); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(460px, 1fr)); gap: 8px; }
  .plot { background: var(--panel); border: 1px solid var(--line); padding: 6px 8px; min-width: 0; }
  .head { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: baseline; margin-bottom: 4px; font-size: 12px; }
  .head b { font-size: 13px; margin-right: 4px; }
  .val { display: inline-flex; gap: 4px; align-items: center; font-family: var(--mono); color: var(--muted); }
  .val .num { color: var(--ink); }
  .sw { width: 10px; height: 2px; display: inline-block; }
  p { margin: 6px 2px; }
</style>
