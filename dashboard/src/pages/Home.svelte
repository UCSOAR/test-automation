<script>
  // Start page: one button, then results grouped so a failure is easy to find.
  import { app } from '../lib/store.svelte.js';
  import RunAll from '../lib/RunAll.svelte';

  let open = $state({});

  const groupOf = (c) => {
    const p = c.name.split('.');
    return (p[0] === 'cmd' || p[0] === 'proto') && p.length > 2 ? `${p[0]}.${p[1]}` : p[0];
  };
  const NAMES = { cmd: 'Board commands', proto: 'Protobuf', sensor: 'Sensors (on-board)', flash: 'Flash',
    uart: 'UART', can: 'CAN', sys: 'System', gps: 'GPS', radio: 'Radio' };
  const title = (g) => {
    const [a, b] = g.split('.');
    return b ? `${NAMES[a] || a} › ${b.replace(/_/g, ' ')}` : (NAMES[a] || a);
  };

  const groups = $derived.by(() => {
    const out = {};
    for (const c of app.st?.cases || []) {
      const g = groupOf(c);
      const r = app.results[c.name];
      const st = r?.status === 'ERROR' || r?.status === 'TIMEOUT' ? 'FAIL' : r?.status;
      (out[g] ||= { name: g, cases: [], PASS: 0, FAIL: 0, SKIP: 0, RUNNING: 0, todo: 0 });
      out[g].cases.push({ c, r });
      if (st && out[g][st] !== undefined) out[g][st]++; else out[g].todo++;
    }
    return Object.values(out).sort((a, b) => (b.FAIL - a.FAIL) || a.name.localeCompare(b.name));
  });
  const total = $derived(groups.reduce((t, g) => ({ PASS: t.PASS + g.PASS, FAIL: t.FAIL + g.FAIL, SKIP: t.SKIP + g.SKIP }),
    { PASS: 0, FAIL: 0, SKIP: 0 }));
  const groupState = (g) => g.RUNNING ? 'RUNNING' : g.FAIL ? 'FAIL' : g.PASS ? 'PASS' : g.SKIP ? 'SKIP' : 'idle';
</script>

<div class="page">
  <section class="panel hero">
    {#if !app.st?.connected}
      <p class="muted">Pick the board's COM port at the top right and press Connect (or choose <b>sim</b> to try it without hardware).</p>
    {/if}
    <RunAll big />
    {#if total.PASS + total.FAIL + total.SKIP}
      <div class="row totals">
        <span class="pill PASS">{total.PASS} passed</span>
        <span class="pill {total.FAIL ? 'FAIL' : 'idle'}">{total.FAIL} failed</span>
        <span class="pill SKIP">{total.SKIP} skipped</span>
      </div>
    {/if}
  </section>

  {#each groups as g (g.name)}
    <section class="panel grp">
      <button class="ghead" onclick={() => (open[g.name] = !open[g.name])} aria-expanded={!!open[g.name]}>
        <span class="chev">{open[g.name] ? '▾' : '▸'}</span>
        <b>{title(g.name)}</b>
        <span class="muted">{g.cases.length} test{g.cases.length === 1 ? '' : 's'}</span>
        <span class="grow"></span>
        {#if g.FAIL}<span class="pill FAIL">{g.FAIL} failed</span>{/if}
        {#if g.PASS}<span class="pill PASS">{g.PASS} ok</span>{/if}
        {#if g.SKIP}<span class="pill SKIP">{g.SKIP} skipped</span>{/if}
        {#if !g.FAIL && !g.PASS && !g.SKIP}<span class="pill {groupState(g)}">{g.RUNNING ? 'running' : 'not run'}</span>{/if}
      </button>
      {#if open[g.name] || g.FAIL}
        <table>
          <tbody>
            {#each g.cases as { c, r } (c.name)}
              <tr>
                <td class="mono">{c.name.split('.').slice(g.name.split('.').length).join('.') || c.name}</td>
                <td><span class="pill {r?.status || (c.gated ? 'gate' : 'idle')}">{r?.status || (c.gated ? 'gated' : '—')}</span></td>
                <td class="num">{r?.ms ?? ''}</td>
                <td class="small">
                  {#if r?.msg}<pre>{r.msg}</pre>
                  {:else if r?.values}<span class="mono">{Object.entries(r.values).filter(([k]) => k !== 'reply' && k !== 'lines').map(([k, v]) => `${k}=${v}`).join('  ')}</span>
                  {:else}<span class="muted">{c.help}</span>{/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </section>
  {:else}
    {#if app.st?.connected}<section class="panel muted">No tests found for this board.</section>{/if}
  {/each}
</div>

<style>
  .page { display: grid; gap: 10px; max-width: 1000px; margin: 0 auto; }
  .hero { display: grid; gap: 12px; justify-items: center; padding: 26px 14px; text-align: center; }
  .totals { justify-content: center; }
  .grp { padding: 0; }
  .ghead { display: flex; gap: 10px; align-items: center; width: 100%; background: transparent; border: 0;
    padding: 12px 14px; text-align: left; cursor: pointer; }
  .chev { width: 12px; color: var(--muted); }
  table { margin: 0 0 6px; }
  td:first-child { padding-left: 36px; width: 34%; }
  .small { font-size: 12.5px; }
  pre { margin: 0; white-space: pre-wrap; font: 12px var(--mono); color: var(--bad); }
</style>
