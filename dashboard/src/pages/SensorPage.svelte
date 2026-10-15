<script>
  import { app, save, cfgCopy, loadHistory, notify, readings } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import PollBar from '../lib/PollBar.svelte';
  import Chart from '../lib/Chart.svelte';
  import { COLORS, fmt, stats, outOfBand, clock } from '../lib/util.js';

  let { dev } = $props();

  loadHistory(dev);

  const device = $derived((app.st?.devices || []).find((d) => d.name === dev) || { name: dev, part: '', expect: '' });
  const rows = $derived(readings(dev));
  const latest = $derived(rows.length ? rows[rows.length - 1] : null);
  const channels = $derived(latest?.values ? Object.keys(latest.values) : []);

  let hidden = $state([]);
  let windowS = $state(60);
  const visible = $derived(channels.filter((c) => !hidden.includes(c)));

  const windowRows = $derived.by(() => {
    if (!rows.length) return [];
    const t0 = rows[rows.length - 1].t - windowS;
    return rows.filter((r) => r.t >= t0 && r.status === 'PASS');
  });
  const chStats = $derived(Object.fromEntries(channels.map((c) => [c,
    stats(windowRows.map((r) => r.values?.[c]).filter((v) => typeof v === 'number'))])));

  // ---- alarms (dashboard.alarms[dev][channel] = {min, max}) ---------------
  // Re-load only when the saved limits change (not on every state refresh),
  // so half-typed edits survive live updates.
  let alarms = $state({});
  const alarmSrc = $derived(JSON.stringify(app.st?.config?.dashboard?.alarms?.[dev] || {}));
  $effect(() => {
    const saved = JSON.parse(alarmSrc);
    const next = {};
    for (const [ch, b] of Object.entries(saved)) next[ch] = { min: b.min ?? '', max: b.max ?? '' };
    alarms = next;
  });
  $effect(() => {
    for (const ch of channels) if (!alarms[ch]) alarms[ch] = { min: '', max: '' };
  });
  async function saveAlarms() {
    const dash = cfgCopy('dashboard', {});
    const clean = {};
    for (const [ch, b] of Object.entries(alarms)) {
      const e = {};
      if (b.min !== '' && b.min !== null && b.min !== undefined) e.min = Number(b.min);
      if (b.max !== '' && b.max !== null && b.max !== undefined) e.max = Number(b.max);
      if (Object.keys(e).length) clean[ch] = e;
    }
    dash.alarms = { ...(dash.alarms || {}), [dev]: clean };
    await save({ dashboard: dash }, `Saved alarm limits for ${dev}`);
  }
  const bands = $derived(visible.length === 1 && alarms[visible[0]]
    ? [{ y: num(alarms[visible[0]].min), label: 'min' }, { y: num(alarms[visible[0]].max), label: 'max' }]
    : []);
  function num(v) { return v === '' || v === null || v === undefined ? undefined : Number(v); }

  // ---- test expectations for sensor.read[dev] -----------------------------
  const key = $derived(`sensor.read[${dev}]`);
  let ov = $state({ expect: '', expectPlus: '', samples: '' });
  const ovSrc = $derived(JSON.stringify(app.st?.config?.overrides?.[key] || {}));
  $effect(() => {
    const o = JSON.parse(ovSrc);
    ov = { expect: o.expect ?? '', expectPlus: o['expect+'] ?? '', samples: o.args?.samples ?? '' };
  });
  async function saveExpect() {
    const all = cfgCopy('overrides', {});
    const o = { ...(all[key] || {}) };
    if (ov.expect.trim()) o.expect = ov.expect.trim(); else delete o.expect;
    if (ov.expectPlus.trim()) o['expect+'] = ov.expectPlus.trim(); else delete o['expect+'];
    const args = { ...(o.args || {}) };
    if (String(ov.samples).trim()) args.samples = Number(ov.samples); else delete args.samples;
    if (Object.keys(args).length) o.args = args; else delete o.args;
    if (Object.keys(o).length) all[key] = o; else delete all[key];
    await save({ overrides: all }, `Saved test limits for ${dev}`);
  }

  // ---- this device's test cases --------------------------------------------
  const cases = $derived((app.st?.cases || []).filter((c) => c.dev === dev));
  async function runMine() {
    try { await api.run({ patterns: [dev] }); } catch (e) { notify(e.message); }
  }
  const effectiveExpect = $derived((app.st?.cases || []).find((c) => c.name === key)?.expect || '');
</script>

<div class="page">
  <div class="row">
    <h2>{dev}</h2><span class="muted mono">{device.part}</span>
    {#if latest}<span class="pill {latest.status}">{latest.status}</span><span class="muted num">{clock(latest.t)}</span>{/if}
    <span class="grow"></span>
    <button class="primary" onclick={runMine} disabled={app.run.active || !app.st?.connected}>Run {dev} tests</button>
  </div>

  <PollBar />

  <section class="panel">
    <div class="row">
      <h3>Live</h3>
      <span class="grow"></span>
      {#each channels as ch, i}
        <label class="legend">
          <input type="checkbox" checked={!hidden.includes(ch)}
                 onchange={() => (hidden = hidden.includes(ch) ? hidden.filter((h) => h !== ch) : [...hidden, ch])} />
          <span class="swatch" style:background={COLORS[i % COLORS.length]}></span>{ch}
        </label>
      {/each}
      <label for="win" class="row">window
        <select id="win" bind:value={windowS}>
          <option value={10}>10 s</option><option value={30}>30 s</option>
          <option value={60}>60 s</option><option value={300}>5 min</option>
        </select>
      </label>
    </div>
    <Chart {rows} {channels} {hidden} {windowS} height={260} {bands} />
    {#if visible.length !== 1}<p class="muted note">Show a single channel to see its alarm limits on the chart.</p>{/if}
  </section>

  <div class="two">
    <section class="panel">
      <div class="row"><h3>Channels</h3><span class="muted">stats over the last {windowS} s</span>
        <span class="grow"></span><button onclick={saveAlarms}>Save alarm limits</button></div>
      <div class="scroll">
        <table>
          <thead><tr><th>channel</th><th>now</th><th>min</th><th>max</th><th>mean</th><th>noise σ</th><th>alarm below</th><th>alarm above</th></tr></thead>
          <tbody>
            {#each channels as ch}
              {@const s = chStats[ch] || {}}
              {@const now = latest?.values?.[ch]}
              <tr>
                <td class="mono">{ch}</td>
                <td class="num" class:hot={outOfBand(now, alarms[ch])}>{fmt(now)}</td>
                <td class="num">{fmt(s.min)}</td><td class="num">{fmt(s.max)}</td>
                <td class="num">{fmt(s.mean)}</td><td class="num">{fmt(s.std)}</td>
                {#if alarms[ch]}
                  <td><input aria-label={`${ch} alarm below`} type="number" step="any" bind:value={alarms[ch].min} style="width:90px" /></td>
                  <td><input aria-label={`${ch} alarm above`} type="number" step="any" bind:value={alarms[ch].max} style="width:90px" /></td>
                {:else}<td></td><td></td>{/if}
              </tr>
            {:else}
              <tr><td colspan="8" class="muted">No readings yet. Start live readings above.</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="muted note">Alarm limits only colour the dashboard. Test pass/fail uses the limits on the right.</p>
    </section>

    <section class="panel form">
      <h3>Test limits for <code>{key}</code></h3>
      <div class="field"><span class="label">from firmware</span><code>{device.expect || '(none)'}</code></div>
      <label class="field" for="ovp"><span class="label">add checks (expect+)</span>
        <input id="ovp" bind:value={ov.expectPlus} placeholder="e.g. acc_norm in [9.6,10.0]" /></label>
      <label class="field" for="ovr"><span class="label">replace all checks (expect)</span>
        <input id="ovr" bind:value={ov.expect} placeholder="leave empty to keep the firmware checks" /></label>
      <label class="field" for="ovs"><span class="label">samples per reading</span>
        <input id="ovs" type="number" min="1" max="256" bind:value={ov.samples} placeholder="firmware default" /></label>
      <div class="field"><span class="label">used by the next run</span><code>{effectiveExpect || '(none)'}</code></div>
      <div class="row"><button class="primary" onclick={saveExpect}>Save test limits</button>
        <span class="muted">Syntax: <code>x in [lo,hi]</code> <code>x&gt;=n</code> <code>x==0x6C</code>, joined with <code>;</code></span></div>
    </section>
  </div>

  <section class="panel">
    <h3>Tests on {dev}</h3>
    <table>
      <thead><tr><th>case</th><th>status</th><th>ms</th><th>details</th></tr></thead>
      <tbody>
        {#each cases as c (c.name)}
          {@const r = app.results[c.name]}
          <tr>
            <td class="mono">{c.name}</td>
            <td><span class="pill {r?.status || (c.gated ? 'gate' : 'idle')}">{r?.status || (c.gated ? 'gated' : 'not run')}</span></td>
            <td class="num">{r?.ms ?? ''}</td>
            <td class="mono small">
              {#if r?.msg}<pre>{r.msg}</pre>{:else if r?.values}{Object.entries(r.values).map(([k, v]) => `${k}=${fmt(v)}`).join('  ')}{/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </section>
</div>

<style>
  .page { display: grid; gap: 16px; }
  .two { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; }
  .legend { display: flex; gap: 5px; align-items: center; font-family: var(--mono); font-size: 12.5px; }
  .swatch { width: 12px; height: 3px; border-radius: 2px; display: inline-block; }
  .hot { color: var(--bad); font-weight: 700; }
  .note { margin: 6px 0 0; font-size: 12.5px; }
  .form { display: grid; gap: 10px; align-content: start; }
  .field { display: grid; gap: 4px; }
  .small { font-size: 12px; }
  pre { margin: 0; white-space: pre-wrap; }
</style>
