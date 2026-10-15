<script>
  import { app, sensors, readings, readingLog, readingCount } from '../lib/store.svelte.js';
  import PollBar from '../lib/PollBar.svelte';
  import Chart from '../lib/Chart.svelte';
  import { fmt, clock, outOfBand, downloadText } from '../lib/util.js';

  let { onOpen } = $props();

  let filter = $state('all');
  let rowsShown = $state(100);

  const alarms = $derived(app.st?.config?.dashboard?.alarms || {});

  // one snapshot per redraw: last 30 s of each sensor (enough for the card charts)
  const snap = $derived.by(() => {
    const out = {};
    for (const d of sensors()) {
      const rows = readings(d.name, 400);
      const l = rows.length ? rows[rows.length - 1] : null;
      out[d.name] = { rows, latest: l, channels: l?.values ? Object.keys(l.values) : [] };
    }
    return out;
  });
  function latest(dev) { return snap[dev]?.latest || null; }
  function cardState(dev) {
    const l = latest(dev);
    if (!l) return { cls: 'idle', text: 'no data' };
    if (l.status !== 'PASS') return { cls: 'bad', text: l.status };
    const band = alarms[dev] || {};
    const hot = Object.entries(l.values || {}).filter(([k, v]) => outOfBand(v, band[k]));
    if (hot.length) return { cls: 'bad', text: `alarm: ${hot.map(([k]) => k).join(', ')}` };
    if (Date.now() / 1000 - l.t > 5) return { cls: 'warn', text: 'stale' };
    return { cls: 'ok', text: 'ok' };
  }

  const logRows = $derived.by(() => {
    const all = readingLog(filter === 'all' ? rowsShown : 5000);
    const rows = filter === 'all' ? all : all.filter((r) => r.dev === filter);
    return rows.slice(-rowsShown).reverse();
  });

  function exportCsv() {
    const lines = ['time,device,status,channel,value'];
    for (const r of readingLog()) {
      if (filter !== 'all' && r.dev !== filter) continue;
      const ts = new Date(r.t * 1000).toISOString();
      const vals = Object.entries(r.values || {});
      if (!vals.length) lines.push(`${ts},${r.dev},${r.status},,`);
      for (const [k, v] of vals) lines.push(`${ts},${r.dev},${r.status},${k},${v}`);
    }
    downloadText(`readings_${filter}_${Date.now()}.csv`, lines.join('\n'), 'text/csv');
  }
</script>

<div class="page">
  <PollBar />

  <section class="grid" aria-label="Sensors">
    {#each sensors() as d (d.name)}
      {@const st = cardState(d.name)}
      {@const l = latest(d.name)}
      <div class="panel card" role="button" tabindex="0" aria-label={`Open ${d.name}`}
           onclick={() => onOpen(d.name)}
           onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onOpen(d.name))}>
        <div class="row head">
          <h3>{d.name}</h3><span class="muted mono">{d.part}</span>
          <span class="grow"></span><span class="pill {st.cls}">{st.text}</span>
        </div>
        <Chart rows={snap[d.name]?.rows || []} channels={snap[d.name]?.channels || []} windowS={30} height={64} compact />
        <table class="vals">
          <tbody>
            {#each Object.entries(l?.values || {}) as [k, v]}
              <tr class:hot={outOfBand(v, (alarms[d.name] || {})[k])}>
                <td class="mono">{k}</td><td class="num right">{fmt(v)}</td>
              </tr>
            {:else}
              <tr><td class="muted">{l?.msg || 'start live readings to see values'}</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else}
      <div class="panel muted">No sensors reported by the board.</div>
    {/each}
  </section>

  <section class="panel">
    <div class="row">
      <h2>Readings log</h2>
      <span class="muted">{readingCount()} readings this session</span>
      <span class="grow"></span>
      <label for="logdev" class="row">sensor
        <select id="logdev" bind:value={filter}>
          <option value="all">all</option>
          {#each sensors() as d}<option value={d.name}>{d.name}</option>{/each}
        </select>
      </label>
      <label for="logn" class="row">show
        <select id="logn" bind:value={rowsShown}>
          <option value={50}>50</option><option value={100}>100</option><option value={300}>300</option>
        </select>
      </label>
      <button onclick={exportCsv} disabled={!readingCount()}>Export CSV</button>
    </div>
    <div class="scroll logwrap">
      <table>
        <thead><tr><th>time</th><th>sensor</th><th>status</th><th>values</th></tr></thead>
        <tbody>
          {#each logRows as r}
            <tr>
              <td class="num">{clock(r.t)}</td>
              <td class="mono">{r.dev}</td>
              <td><span class="pill {r.status}">{r.status}</span></td>
              <td class="mono vals-inline">
                {#each Object.entries(r.values || {}) as [k, v]}
                  <span class:hot={outOfBand(v, (alarms[r.dev] || {})[k])}>{k}=<b>{fmt(v)}</b></span>
                {/each}
                {#if r.msg}<span class="muted">{r.msg}</span>{/if}
              </td>
            </tr>
          {:else}
            <tr><td colspan="4" class="muted">No readings yet. Press “Start live”.</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  </section>
</div>

<style>
  .page { display: grid; gap: 16px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
  .card { text-align: left; display: grid; gap: 8px; cursor: pointer; font: inherit; }
  .card:hover { border-color: var(--accent); }
  .head h3 { font-size: 16px; }
  .vals td { padding: 2px 4px; border: 0; }
  .right { text-align: right; }
  .hot, .hot b { color: var(--bad); font-weight: 700; }
  .logwrap { max-height: 480px; margin-top: 8px; }
  .vals-inline { display: flex; flex-wrap: wrap; gap: 4px 14px; }
</style>
