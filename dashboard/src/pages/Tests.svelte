<script>
  import { app, save, cfgCopy, notify } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { fmt, splitList } from '../lib/util.js';
  import { flatten, rebuild } from '../lib/commands.js';
  import QuickTests from '../lib/QuickTests.svelte';

  // ---- run controls --------------------------------------------------------
  let profile = $state('');
  let gates = $state({ destructive: false, slow: false, manual: false });
  let filter = $state('');
  let selected = $state({});           // case name -> true
  let open = $state('');               // expanded case

  const cases = $derived(app.st?.cases || []);
  const profiles = $derived(Object.keys(app.st?.config?.profiles || {}));
  const shown = $derived.by(() => {
    const f = filter.trim().toLowerCase();
    return f ? cases.filter((c) => [c.name, c.test, c.suite, c.dev || ''].some((k) => k.toLowerCase().includes(f))) : cases;
  });
  const groups = $derived.by(() => {
    const g = {};
    for (const c of shown) (g[c.suite] ||= []).push(c);
    return Object.entries(g).sort(([a], [b]) => a.localeCompare(b));
  });
  const nSel = $derived(Object.values(selected).filter(Boolean).length);
  const pct = $derived(app.run.total ? Math.round((100 * app.run.done) / app.run.total) : 0);

  async function run(patterns) {
    try {
      await api.run({ patterns, profile: profile || undefined, ...gates });
    } catch (e) { notify(e.message); }
  }
  const runSelected = () => run(Object.keys(selected).filter((k) => selected[k]));
  const runShown = () => run(filter.trim() ? shown.map((c) => c.name) : []);
  function toggleGroup(list, on) { for (const c of list) selected[c.name] = on; }

  // ---- per-case overrides --------------------------------------------------
  let edit = $state({ args: {}, expect: '', expectPlus: '' });
  function openCase(c) {
    if (open === c.name) { open = ''; return; }
    open = c.name;
    const o = cfgCopy('overrides', {})[c.name] || {};
    const args = {};
    for (const k of Object.keys(c.arg_defaults || {})) args[k] = o.args?.[k] ?? '';
    edit = { args, expect: o.expect ?? '', expectPlus: o['expect+'] ?? '' };
  }
  async function saveCase(c) {
    const all = cfgCopy('overrides', {});
    const o = { ...(all[c.name] || {}) };
    const args = {};
    for (const [k, v] of Object.entries(edit.args)) if (String(v).trim() !== '') args[k] = isNaN(Number(v)) ? v : Number(v);
    if (Object.keys(args).length) o.args = args; else delete o.args;
    if (edit.expect.trim()) o.expect = edit.expect.trim(); else delete o.expect;
    if (edit.expectPlus.trim()) o['expect+'] = edit.expectPlus.trim(); else delete o['expect+'];
    if (Object.keys(o).length) all[c.name] = o; else delete all[c.name];
    await save({ overrides: all }, `Saved ${c.name}`);
  }

  // ---- defaults + profiles -------------------------------------------------
  let suites = $state({ include: '', exclude: '', destructive: false, slow: false, manual: false });
  let profRows = $state([]);
  const suitesSrc = $derived(JSON.stringify(app.st?.config?.suites || {}));
  const profSrc = $derived(JSON.stringify(app.st?.config?.profiles || {}));
  $effect(() => {
    const s = JSON.parse(suitesSrc);
    suites = { include: (s.include || []).join(', '), exclude: (s.exclude || []).join(', '),
      destructive: !!s.destructive, slow: !!s.slow, manual: !!s.manual };
  });
  $effect(() => {
    profRows = Object.entries(JSON.parse(profSrc)).map(([name, p]) => ({
      name, include: (p.include || []).join(', '), exclude: (p.exclude || []).join(', '),
      destructive: !!p.destructive, slow: !!p.slow, manual: !!p.manual }));
  });
  function packSuite(r) {
    const o = { include: splitList(r.include).length ? splitList(r.include) : ['*'] };
    if (splitList(r.exclude).length) o.exclude = splitList(r.exclude);
    for (const g of ['destructive', 'slow', 'manual']) if (r[g]) o[g] = true;
    return o;
  }
  const saveSuites = () => save({ suites: { exclude: [], destructive: false, slow: false, manual: false, ...packSuite(suites) } }, 'Saved default selection');
  async function saveProfiles() {
    const out = {};
    for (const r of profRows) if (r.name.trim()) out[r.name.trim()] = packSuite(r);
    await save({ profiles: out }, 'Saved profiles');
  }

  // ---- board commands (commands: tree) -------------------------------------
  let cmdRows = $state([]);
  let cmdRoot = $state({ not: '', timeout_ms: '' });
  const cmdSrc = $derived(JSON.stringify(app.st?.config?.commands || {}));
  $effect(() => {
    const tree = JSON.parse(cmdSrc);
    cmdRows = flatten(tree);
    cmdRoot = { not: Array.isArray(tree.not) ? tree.not.join(' && ') : (tree.not ?? ''), timeout_ms: tree.timeout_ms ?? '' };
  });
  function addCmd() {
    cmdRows = [...cmdRows, { id: Math.random().toString(36).slice(2), block: cmdRows.at(-1)?.block || 'system', name: '',
      send: '', expect: '', not: '', timeout_ms: '', manual: false, destructive: false, reboots: false, help: '' }];
  }
  async function saveCommands() {
    const original = JSON.parse(cmdSrc);
    const tree = rebuild(original, cmdRows);
    const n = cmdRoot.not.split(' && ').map((s) => s.trim()).filter(Boolean);
    if (n.length) tree.not = n.length === 1 ? n[0] : n; else delete tree.not;
    if (String(cmdRoot.timeout_ms).trim()) tree.timeout_ms = Number(cmdRoot.timeout_ms); else delete tree.timeout_ms;
    await save({ commands: tree }, 'Saved board commands');
  }
</script>

<div class="page">
  <p class="muted intro">Advanced: run single tests, change inputs and limits, edit profiles and board commands.
    For everyday use, the <b>Run tests</b> tab is all you need.</p>
  <!-- ======================= run bar ======================= -->
  <section class="panel runbar">
    <div class="row">
      <label for="prof" class="row">profile
        <select id="prof" bind:value={profile}>
          <option value="">(default selection)</option>
          {#each profiles as p}<option value={p}>{p}</option>{/each}
        </select>
      </label>
      {#each ['destructive', 'slow', 'manual'] as g}
        <label class="row gate"><input type="checkbox" bind:checked={gates[g]} />{g}</label>
      {/each}
      <input class="grow" placeholder="filter: imu, sensor.read, cmd.system, *.whoami…" bind:value={filter} aria-label="Filter tests" />
      {#if app.run.active}
        <button class="danger" onclick={() => api.stop()}>■ Stop</button>
      {:else}
        <button onclick={runSelected} disabled={!nSel || !app.st?.connected}>Run selected ({nSel})</button>
        <button class="primary" onclick={runShown} disabled={!app.st?.connected}>▶ Run {filter.trim() ? 'shown' : 'all selected by profile'}</button>
      {/if}
    </div>
    {#if app.run.active || app.run.counts}
      <div class="progress" aria-label="Run progress"><div style:width={(app.run.active ? pct : 100) + '%'}></div></div>
      <div class="muted">
        {#if app.run.active}Running {app.run.done}/{app.run.total}…
        {:else}Last run: <b class="ok">{app.run.counts.PASS} passed</b> · <b class="bad">{app.run.counts.FAIL} failed</b> · {app.run.counts.SKIP} skipped{/if}
      </div>
    {/if}
    <QuickTests />
    <p class="muted hint">Gated tests (destructive / slow / manual) only run when their box is ticked or the profile allows them. Click a test to change its inputs and limits.</p>
  </section>

  <!-- ======================= cases ======================= -->
  {#each groups as [suite, list] (suite)}
    <section class="panel">
      <div class="row">
        <h3>{suite}</h3><span class="muted">{list.length}</span><span class="grow"></span>
        <button onclick={() => toggleGroup(list, true)}>select all</button>
        <button onclick={() => toggleGroup(list, false)}>none</button>
      </div>
      <table>
        <thead><tr><th></th><th>test</th><th>status</th><th>ms</th><th>checks</th><th>result</th></tr></thead>
        <tbody>
          {#each list as c (c.name)}
            {@const r = app.results[c.name]}
            <tr class="case" class:open={open === c.name}>
              <td><input type="checkbox" aria-label={`select ${c.name}`} bind:checked={selected[c.name]} /></td>
              <td>
                <button class="link mono" onclick={() => openCase(c)}>{c.name}</button>
                {#each c.flags as f}<span class="pill gate">{f}</span>{/each}
                <div class="muted small">{c.help}</div>
              </td>
              <td><span class="pill {r?.status || (c.gated ? 'gate' : 'idle')}">{r?.status || (c.gated ? 'gated' : '—')}</span></td>
              <td class="num">{r?.ms ?? ''}</td>
              <td class="mono small">{c.kind === 'command' ? '' : c.expect}</td>
              <td class="mono small res">
                {#if r?.msg}<pre>{r.msg}</pre>
                {:else if r?.values}{Object.entries(r.values).filter(([k]) => k !== 'reply').map(([k, v]) => `${k}=${fmt(v)}`).join('  ')}{/if}
              </td>
            </tr>
            {#if open === c.name}
              <tr class="editor"><td></td><td colspan="5">
                {#if c.kind === 'command'}
                  <p class="muted">Board commands are edited in “Board commands” below.</p>
                  {#if r?.values?.reply}<pre class="reply">{r.values.reply}</pre>{/if}
                {:else}
                  <div class="edit-grid">
                    {#each Object.entries(c.arg_defaults || {}) as [k, def]}
                      <label class="field"><span class="label">{k}</span>
                        <input bind:value={edit.args[k]} placeholder={`default ${def}`} /></label>
                    {/each}
                    <label class="field wide"><span class="label">add checks (expect+)</span>
                      <input bind:value={edit.expectPlus} placeholder="e.g. id_match==1; temp_c<40" /></label>
                    <label class="field wide"><span class="label">replace all checks (expect)</span>
                      <input bind:value={edit.expect} placeholder={c.expect || 'firmware checks'} /></label>
                  </div>
                  <div class="row"><button class="primary" onclick={() => saveCase(c)}>Save {c.name}</button>
                    <button onclick={() => run([c.name])} disabled={app.run.active}>Run it</button></div>
                {/if}
              </td></tr>
            {/if}
          {/each}
        </tbody>
      </table>
    </section>
  {:else}
    <section class="panel muted">{app.st?.connected ? 'No tests match.' : 'Connect a board (or start with --port sim) to see its tests.'}</section>
  {/each}

  <!-- ======================= selection + profiles ======================= -->
  <section class="panel">
    <h3>Default selection and profiles</h3>
    <p class="muted hint">Patterns: a suite (<code>sensor</code>), a test (<code>sensor.read</code>), a device (<code>imu</code>), a case (<code>imu.read</code>), or globs (<code>*.whoami</code>), comma-separated.</p>
    <table>
      <thead><tr><th>name</th><th>include</th><th>exclude</th><th>destructive</th><th>slow</th><th>manual</th><th></th></tr></thead>
      <tbody>
        <tr>
          <td><b>default</b></td>
          <td><input bind:value={suites.include} aria-label="default include" /></td>
          <td><input bind:value={suites.exclude} aria-label="default exclude" /></td>
          <td><input type="checkbox" bind:checked={suites.destructive} aria-label="default destructive" /></td>
          <td><input type="checkbox" bind:checked={suites.slow} aria-label="default slow" /></td>
          <td><input type="checkbox" bind:checked={suites.manual} aria-label="default manual" /></td>
          <td><button onclick={saveSuites}>Save</button></td>
        </tr>
        {#each profRows as p, i}
          <tr>
            <td><input bind:value={p.name} size="10" aria-label="profile name" /></td>
            <td><input bind:value={p.include} aria-label="profile include" /></td>
            <td><input bind:value={p.exclude} aria-label="profile exclude" /></td>
            <td><input type="checkbox" bind:checked={p.destructive} aria-label="profile destructive" /></td>
            <td><input type="checkbox" bind:checked={p.slow} aria-label="profile slow" /></td>
            <td><input type="checkbox" bind:checked={p.manual} aria-label="profile manual" /></td>
            <td><button class="danger" onclick={() => (profRows = profRows.filter((_, j) => j !== i))}>remove</button></td>
          </tr>
        {/each}
      </tbody>
    </table>
    <div class="row"><button onclick={() => (profRows = [...profRows, { name: 'new', include: '*', exclude: '', destructive: false, slow: false, manual: false }])}>+ profile</button>
      <button class="primary" onclick={saveProfiles}>Save profiles</button></div>
  </section>

  <!-- ======================= board commands ======================= -->
  <section class="panel">
    <h3>Board commands</h3>
    <p class="muted hint">Each row sends a line to the board and checks the reply. <b>block</b> groups rows (use <code>/</code> to nest). Several patterns: separate with <code>&amp;&amp;</code>. <b>not</b>: blank = inherit, <code>-</code> = none.</p>
    <div class="row">
      <label class="row" for="cnot">every command must NOT reply <input id="cnot" bind:value={cmdRoot.not} placeholder="unknown command" /></label>
      <label class="row" for="ctmo">timeout <input id="ctmo" type="number" bind:value={cmdRoot.timeout_ms} placeholder="500" style="width:80px" /> ms</label>
    </div>
    <div class="scroll">
      <table class="cmds">
        <thead><tr><th>block</th><th>name</th><th>send</th><th>expect reply</th><th>not</th><th>ms</th><th>manual</th><th>destr.</th><th>reboots</th><th>last</th><th></th></tr></thead>
        <tbody>
          {#each cmdRows as r, i (r.id)}
            {@const name = `cmd.${r.block ? r.block.replaceAll('/', '.') + '.' : ''}${r.name}`}
            <tr>
              <td><input bind:value={r.block} size="10" aria-label="block" /></td>
              <td><input bind:value={r.name} size="12" aria-label="name" /></td>
              <td><input bind:value={r.send} size="10" placeholder={r.name} aria-label="send" /></td>
              <td><input bind:value={r.expect} size="22" aria-label="expect" /></td>
              <td><input bind:value={r.not} size="10" aria-label="not" /></td>
              <td><input bind:value={r.timeout_ms} size="4" aria-label="timeout" /></td>
              <td><input type="checkbox" bind:checked={r.manual} aria-label="manual" /></td>
              <td><input type="checkbox" bind:checked={r.destructive} aria-label="destructive" /></td>
              <td><input type="checkbox" bind:checked={r.reboots} aria-label="reboots" /></td>
              <td><span class="pill {app.results[name]?.status || 'idle'}">{app.results[name]?.status || '—'}</span></td>
              <td><button class="danger" aria-label="remove" onclick={() => (cmdRows = cmdRows.filter((_, j) => j !== i))}>✕</button></td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    <div class="row"><button onclick={addCmd}>+ command</button>
      <button class="primary" onclick={saveCommands}>Save board commands</button>
      <button onclick={() => run(['cmd'])} disabled={app.run.active}>Run all commands</button></div>
  </section>

  <p class="muted hint">Saved to <code>{app.st?.dash_file}</code>. Those sections replace the same sections of <code>soartest.yaml</code>, and <code>./sts run</code> uses them too.</p>
</div>

<style>
  .page { display: grid; gap: 16px; }
  .runbar { display: grid; gap: 8px; }
  .gate { font-family: var(--mono); font-size: 12.5px; }
  .hint { margin: 0; font-size: 12.5px; }
  .progress { height: 6px; background: var(--panel-2); border-radius: 3px; overflow: hidden; }
  .progress div { height: 100%; background: var(--accent); transition: width .2s; }
  .ok { color: var(--ok); } .bad { color: var(--bad); }
  .link { border: 0; background: none; padding: 0; color: var(--ink); text-decoration: underline dotted; cursor: pointer; }
  .small { font-size: 12px; }
  .res { max-width: 420px; }
  pre { margin: 0; white-space: pre-wrap; }
  .reply { background: var(--panel-2); padding: 8px; border-radius: 6px; font-family: var(--mono); font-size: 12px; }
  tr.open td { background: var(--panel-2); }
  tr.editor td { background: var(--panel-2); }
  .edit-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 8px; margin-bottom: 8px; }
  .field { display: grid; gap: 3px; }
  .field.wide { grid-column: 1 / -1; }
  td .pill { margin-left: 4px; }
  .cmds input { width: 100%; min-width: 60px; }
  .cmds input[type=checkbox] { width: auto; min-width: 0; }
  .intro { margin: 0; }
</style>
