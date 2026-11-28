<script>
  // Start page: run everything, then one table of results grouped by area.
  import { app } from '../lib/store.svelte.js';
  import RunAll from '../lib/RunAll.svelte';

  let open = $state({});

  const groupOf = (c) => {
    const p = c.name.split('.');
    return (p[0] === 'cmd' || p[0] === 'proto') && p.length > 2 ? `${p[0]}.${p[1]}` : p[0];
  };

  const groups = $derived.by(() => {
    const out = {};
    for (const c of app.st?.cases || []) {
      const g = groupOf(c);
      const r = app.results[c.name];
      const st = r?.status === 'ERROR' || r?.status === 'TIMEOUT' ? 'FAIL' : r?.status;
      out[g] ||= { name: g, cases: [], PASS: 0, FAIL: 0, SKIP: 0, RUNNING: 0 };
      out[g].cases.push({ c, r });
      if (st in out[g]) out[g][st]++;
    }
    return Object.values(out).sort((a, b) => a.name.localeCompare(b.name));
  });
  const total = $derived(groups.reduce((t, g) => ({ PASS: t.PASS + g.PASS, FAIL: t.FAIL + g.FAIL, SKIP: t.SKIP + g.SKIP }),
    { PASS: 0, FAIL: 0, SKIP: 0 }));
  const shortName = (c, g) => c.name.split('.').slice(g.split('.').length).join('.') || c.name;
  const details = (r, c) => r?.msg || (r?.values ? Object.entries(r.values)
    .filter(([k]) => k !== 'reply' && k !== 'lines').map(([k, v]) => `${k}=${v}`).join('  ') : '');
</script>

<div class="page">
  <div class="bar">
    <RunAll />
    <span class="grow"></span>
    {#if total.PASS + total.FAIL + total.SKIP}
      <span class="num">
        <span class="pill PASS">{total.PASS} passed</span>,
        <span class="pill {total.FAIL ? 'FAIL' : 'idle'}">{total.FAIL} failed</span>,
        <span class="pill SKIP">{total.SKIP} skipped</span>
      </span>
    {/if}
  </div>

  {#if !app.st?.connected}
    <p class="muted">No board connected. Choose a port at the top right (or "sim") and press Connect.</p>
  {:else if !groups.length}
    <p class="muted">This board reported no tests.</p>
  {:else}
    <table class="results">
      <thead><tr><th>Test</th><th class="st">Result</th><th class="ms">ms</th><th>Details</th></tr></thead>
      <tbody>
        {#each groups as g (g.name)}
          {@const show = open[g.name] ?? g.FAIL > 0}
          <tr class="ghead" onclick={() => (open[g.name] = !show)}>
            <td colspan="2"><span class="tog">{show ? '-' : '+'}</span> <b>{g.name}</b> <span class="muted">({g.cases.length})</span></td>
            <td colspan="2" class="sum">
              {#if g.RUNNING}<span class="pill RUNNING">running</span>{/if}
              {#if g.FAIL}<span class="pill FAIL">{g.FAIL} failed</span>{/if}
              {#if g.PASS}<span class="pill PASS">{g.PASS} passed</span>{/if}
              {#if g.SKIP}<span class="pill SKIP">{g.SKIP} skipped</span>{/if}
            </td>
          </tr>
          {#if show}
            {#each g.cases as { c, r } (c.name)}
              <tr>
                <td class="mono name">{shortName(c, g.name)}</td>
                <td class="st"><span class="pill {r?.status || (c.gated ? 'gate' : 'idle')}">{r?.status || (c.gated ? 'gated' : '')}</span></td>
                <td class="num ms">{r?.ms ?? ''}</td>
                <td class="det" class:err={r?.status === 'FAIL' || r?.status === 'ERROR'}>{details(r, c) || c.help}</td>
              </tr>
            {/each}
          {/if}
        {/each}
      </tbody>
    </table>
  {/if}
</div>

<style>
  .page { display: grid; gap: 8px; }
  .bar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 8px 10px;
    background: var(--panel); border: 1px solid var(--line); }
  .results { background: var(--panel); border: 1px solid var(--line); }
  .ghead { background: var(--panel-2); cursor: pointer; user-select: none; }
  .ghead:hover { background: var(--accent-soft); }
  .tog { display: inline-block; width: 10px; font-family: var(--mono); color: var(--muted); }
  .sum { text-align: right; }
  .sum .pill { margin-left: 10px; }
  .name { padding-left: 26px; }
  .st { width: 80px; }
  .ms { width: 60px; text-align: right; }
  .det { font: 12px var(--mono); color: var(--muted); white-space: pre-wrap; word-break: break-word; }
  .det.err { color: var(--bad); }
  p { margin: 6px 2px; }
</style>
