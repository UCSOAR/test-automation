<script>
  // Protobuf terminal: type a command, see it wrapped in SoarProto (fields, bytes,
  // frame), what the firmware should do, and what both UARTs actually showed.
  import { app, notify, save, protoFrames, protoExchanges, clearProto, seedFrames } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { clock } from '../lib/util.js';

  let info = $state(null);               // GET /api/proto
  let text = $state('');
  let corrupt = $state('');
  let source = $state('');
  let target = $state('');
  let preview = $state(null);
  let previewErr = $state('');
  let busy = $state(false);
  let portInput = $state('');
  let ports = $state([]);
  async function scan() {
    try { ports = await api.ports(); } catch { ports = [{ device: 'sim', description: 'simulated board' }]; }
  }
  scan();
  let hideChatter = $state(true);
  let saveName = $state('');
  let history = [];
  let hpos = -1;

  async function load() {
    try {
      info = await api.proto();
      seedFrames(info.recent);
      if (!portInput) portInput = info.port || 'none';
    } catch (e) { info = { connected: false, error: e.message }; }
  }
  // reload the catalogue when the saved config changes
  const cfgKey = $derived(JSON.stringify(app.st?.config?.proto_messages || {}) + (app.st?.proto?.port || ''));
  $effect(() => { cfgKey; load(); });

  // What actually gets sent: the text plus the pickers
  const full = $derived.by(() => {
    let t = text.trim();
    if (!t) return '';
    if (source && !/\bsource=/.test(t)) t += ` source=${source}`;
    if (target && !/\btarget=/.test(t)) t += ` target=${target}`;
    if (corrupt && !/\bcorrupt=/.test(t)) t += ` corrupt=${corrupt}`;
    return t;
  });

  let timer;
  $effect(() => {
    const t = full;
    clearTimeout(timer);
    if (!t || !info?.connected) { preview = null; previewErr = ''; return; }
    timer = setTimeout(async () => {
      try { preview = await api.protoPreview(t); previewErr = ''; }
      catch (e) { preview = null; previewErr = e.message; }
    }, 200);
  });

  async function send(t = full) {
    if (!t || busy) return;
    busy = true;
    try {
      await api.protoSend(t);                // the result arrives as an `exchange` event
      history = [t, ...history.filter((h) => h !== t)].slice(0, 50);
      hpos = -1;
    } catch (e) { notify(e.message); }
    busy = false;
  }
  function keys(e) {
    if (e.key === 'Enter') { e.preventDefault(); send(); }
    else if (e.key === 'ArrowUp' && history.length) { e.preventDefault(); hpos = Math.min(hpos + 1, history.length - 1); text = history[hpos]; }
    else if (e.key === 'ArrowDown') { e.preventDefault(); hpos = Math.max(hpos - 1, -1); text = hpos < 0 ? '' : history[hpos]; }
  }

  async function connect() {
    try { info = await api.protoConnect(portInput || 'none'); }
    catch (e) { notify(e.message); }
  }

  async function saveNamed() {
    const name = saveName.trim();
    if (!name || !full) return;
    const tree = JSON.parse(JSON.stringify(app.st?.config?.proto_messages || {}));
    const path = name.includes('.') ? name.split('.') : ['custom', name];
    let node = tree;
    for (const p of path.slice(0, -1)) node = node[p] = node[p] && typeof node[p] === 'object' ? node[p] : {};
    node[path.at(-1)] = { send: text.trim(), ...(corrupt ? { corrupt } : {}), ...(source ? { as: source } : {}), ...(target ? { to: target } : {}) };
    if (await save({ proto_messages: tree }, `Saved proto message ${path.join('.')}`)) saveName = '';
  }

  const CHATTER = ['ControlMessage.sys_state', 'TelemetryMessage'];
  const isChatter = (f) => CHATTER.some((c) => (f.kind || '').startsWith(c));
  const frames = $derived(protoFrames(400).filter((f) => !(hideChatter && f.dir === '<' && isChatter(f))).slice(-200).reverse());
  const exchanges = $derived(protoExchanges());
  const telemetry = $derived.by(() => {               // latest value of each periodic frame kind
    const out = {};
    for (const f of protoFrames(60)) if (f.dir === '<' && isChatter(f)) out[f.kind] = f;
    return Object.values(out);
  });

  const MARK = { pass: 'ok', fail: 'FAIL', manual: 'check', unchecked: '-' };
  const ex = ['PBB_OPEN_MEV', 'PBB_CLOSE_MEV', 'PBB_CLOSE_MEV corrupt=crc', 'PBB_OPEN_MEV source=NODE_RCU',
    'RSC_GOTO_TEST', 'ControlMessage {"ping": {"ping_ack_id": 1}}', 'SYS_RESET'];
</script>

<div class="page">
  <section class="panel row">
    <h2>Protobuf terminal</h2>
    {#if info?.connected}
      <span class="pill ok">protocol UART {info.port}</span>
      <span class="muted mono">{info.as} to {info.to}, {info.baud} baud</span>
    {:else}
      <span class="pill bad">not open</span><span class="muted">{info?.error || ''}</span>
    {/if}
    <span class="grow"></span>
    <select bind:value={portInput} onfocus={scan} aria-label="Protocol UART port">
      <option value="none">off</option>
      {#each ports as p}<option value={p.device}>{p.device}{p.description ? ' – ' + p.description.slice(0, 32) : ''}</option>{/each}
      {#if portInput && portInput !== 'none' && !ports.some((p) => p.device === portInput)}<option value={portInput}>{portInput}</option>{/if}
    </select>
    <button onclick={connect}>Open</button>
    <button onclick={clearProto}>Clear</button>
  </section>

  <div class="cols">
    <!-- ================= composer ================= -->
    <section class="panel compose">
      <h3>Send</h3>
      <div class="row">
        <input class="grow mono" list="enumvals" bind:value={text} onkeydown={keys} aria-label="Message"
               placeholder="PBB_OPEN_MEV · open_mev · CommandMessage pbb_command=PBB_CLOSE_MEV" disabled={!info?.connected} />
        <button class="primary" onclick={() => send()} disabled={!info?.connected || !full || busy || !!previewErr}>{busy ? 'Waiting' : 'Send'}</button>
      </div>
      <datalist id="enumvals">
        {#each info?.catalogue || [] as m}<option value={m.name}></option>{/each}
        {#each info?.enums || [] as v}<option value={v}></option>{/each}
      </datalist>
      <div class="row small">
        <label class="row">source
          <select bind:value={source}><option value="">({info?.as || 'default'})</option>{#each info?.nodes || [] as n}<option>{n}</option>{/each}</select></label>
        <label class="row">target
          <select bind:value={target}><option value="">({info?.to || 'default'})</option>{#each info?.nodes || [] as n}<option>{n}</option>{/each}</select></label>
        <label class="row">break it
          <select bind:value={corrupt}>
            <option value="">no</option><option value="crc">bad CRC</option><option value="cobs">bad COBS</option><option value="short">too short</option>
          </select></label>
      </div>
      <div class="row small">
        {#each ex as e}<button class="mono chip" onclick={() => (text = e)}>{e}</button>{/each}
      </div>

      {#if previewErr}
        <p class="bad">{previewErr}</p>
      {:else if preview}
        {@const s = preview.sent}
        <div class="box">
          <div class="lbl">message</div>
          <div class="mono">{s.wrapper || 'raw bytes'}{#if preview.name} <span class="muted">(named: {preview.name})</span>{/if}</div>
          <pre class="tree">{JSON.stringify(s.fields, null, 2)}</pre>
          {#if !s.parts.raw}
            <div class="lbl">bytes</div>
            <div class="bytes mono">
              <span class="b id" title="message id">{s.parts.id.toString(16).padStart(2, '0')}</span>
              <span class="b pl" title="protobuf payload">{s.parts.payload || '(empty)'}</span>
              <span class="b crc" title="CRC16-XMODEM, little endian">{s.parts.crc.slice(2)} {s.parts.crc.slice(0, 2)}</span>
              <span class="muted">then COBS</span>
            </div>
            <div class="legend small muted"><span class="b id">id</span> <span class="b pl">protobuf</span> <span class="b crc">crc16</span>{#if s.corrupt} <span class="pill bad">corrupt={s.corrupt}</span>{/if}</div>
          {/if}
          <div class="mono wire">{s.parts.wire} <span class="muted">({s.parts.len} bytes on the wire)</span></div>
        </div>
        <div class="box">
          <div class="lbl">expected <span class="muted">(from {preview.expect.source})</span></div>
          <ul class="exp">
            {#each preview.expect.debug || [] as d}<li>debug UART shows <code>{d}</code></li>{/each}
            {#each preview.expect.debug_not || [] as d}<li>debug UART does <b>not</b> show <code>{d}</code></li>{/each}
            {#each preview.expect.reply || [] as r}<li>reply frame: <code>{r}</code></li>{/each}
            {#if preview.expect.effect}<li>board: {preview.expect.effect}</li>{/if}
          </ul>
        </div>
        <div class="row small">
          <input placeholder="name, e.g. valves.vent_test" bind:value={saveName} aria-label="Name" />
          <button onclick={saveNamed} disabled={!saveName.trim()}>Save as named message (+ test)</button>
        </div>
      {:else}
        <p class="muted">Type an enum value (<code>PBB_OPEN_MEV</code>), a named message, or <code>Message field=value</code>. The encoding and the expected reaction show here before you send.</p>
      {/if}

      <h3>Named messages <span class="muted small">from soartest.yaml proto.messages, also run as tests proto.*</span></h3>
      <div class="cat">
        {#each info?.catalogue || [] as m}
          <div class="item">
            <div class="row">
              <b class="mono">{m.name}</b>
              {#if m.flags & 1}<span class="pill warn" title="moves hardware">destructive</span>{/if}
              <span class="grow"></span>
              <button onclick={() => (text = m.name)}>Edit</button>
              <button class="primary" onclick={() => send(m.name)} disabled={busy}>Send</button>
            </div>
            {#if m.error}<div class="bad small">{m.error}</div>
            {:else}
              <div class="mono small">{m.send}{m.corrupt ? ` corrupt=${m.corrupt}` : ''}</div>
              <div class="muted small">{m.expect.effect}</div>
            {/if}
          </div>
        {:else}
          <p class="muted">None yet. Add <code>proto.messages</code> to soartest.yaml, or save one above.</p>
        {/each}
      </div>
    </section>

    <!-- ================= results ================= -->
    <section class="panel results">
      <h3>Results</h3>
      {#each exchanges as x (x.t)}
        <div class="ex {x.status}">
          <div class="row">
            <span class="pill {x.status}">{x.status}</span>
            <b class="mono">{x.name || x.sent.text}</b>
            <span class="grow"></span><span class="muted num">{clock(x.t)} · {x.ms} ms</span>
          </div>
          <div class="mono small muted">{x.sent.parts.wire}</div>
          <table class="checks">
            <tbody>
              {#each x.checks as c}
                <tr class={c.status}>
                  <td class="m">{MARK[c.status]}</td>
                  <td>{c.what}: <code>{c.want}</code></td>
                  <td class="muted">{c.detail}</td>
                </tr>
              {/each}
            </tbody>
          </table>
          {#if x.debug?.length}
            <div class="obs mono small">{#each x.debug as l}<div>debug &lt; {l}</div>{/each}</div>
          {/if}
          {#each x.frames.filter((f) => !isChatter(f)) as f}
            <div class="obs mono small">frame &lt; {f.kind} {f.text}{f.error ? ` !${f.error}` : ''}</div>
          {/each}
        </div>
      {:else}
        <p class="muted">Send something to see what happened and whether it matched.</p>
      {/each}
    </section>
  </div>

  <section class="panel">
    <div class="row">
      <h3>Protocol UART traffic</h3>
      {#each telemetry as t}<span class="pill idle mono" title={t.text}>{t.kind.split('.').pop()}: {t.text.replace(/^.*?(\w+\{)/, '$1')}</span>{/each}
      <span class="grow"></span>
      <label class="row"><input type="checkbox" bind:checked={hideChatter} />hide periodic frames</label>
    </div>
    <div class="term">
      {#each frames as f}
        <div class="ln {f.dir === '>' ? 'tx' : 'rx'}" class:err={!!f.error} title={f.wire}>
          <span class="muted">{clock(f.t)}</span><span>{f.dir}</span><span class="k">{f.kind}</span><span>{f.text}{f.error ? `  !${f.error}` : ''}</span>
        </div>
      {:else}
        <div class="muted">No frames yet.</div>
      {/each}
    </div>
  </section>
</div>

<style>
  .page { display: grid; gap: 16px; }
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; align-items: start; }
  .compose, .results { display: grid; gap: 10px; align-content: start; }
  .small { font-size: 12.5px; }
  .chip { padding: 2px 8px; font-size: 12px; }
  .box { border: 1px solid var(--line); border-radius: 2px; padding: 8px 10px; display: grid; gap: 4px; background: var(--panel-2); }
  .lbl { font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .tree { margin: 0; font: 12px/1.4 var(--mono); max-height: 180px; overflow: auto; }
  .bytes { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
  .b { padding: 1px 5px; border-radius: 4px; }
  .b.id { background: var(--accent-soft); }
  .b.pl { background: var(--ok-soft); }
  .b.crc { background: var(--warn-soft); }
  .wire { word-break: break-all; font-size: 12.5px; }
  .exp { margin: 0; padding-left: 18px; }
  .cat { display: grid; gap: 6px; max-height: 420px; overflow: auto; }
  .item { border: 1px solid var(--line); border-radius: 2px; padding: 6px 8px; display: grid; gap: 2px; }
  .ex { border: 1px solid var(--line); border-left-width: 4px; border-radius: 2px; padding: 8px 10px; display: grid; gap: 6px; }
  .ex.PASS { border-left-color: var(--ok); }
  .ex.FAIL { border-left-color: var(--bad); }
  .ex.SKIP { border-left-color: var(--skip); }
  .results { max-height: 900px; overflow: auto; }
  .checks td { padding: 2px 6px; border: 0; vertical-align: top; }
  .checks .m { width: 18px; text-align: center; }
  .checks .pass .m { color: var(--ok); }
  .checks .fail .m, .checks .fail { color: var(--bad); }
  .obs { color: var(--muted); }
  .term { background: var(--panel); border: 1px solid var(--line); border-radius: 2px; padding: 8px 10px;
    max-height: 320px; overflow: auto; font: 12.5px/1.45 var(--mono); margin-top: 8px; }
  .ln { display: grid; grid-template-columns: 96px 14px 210px 1fr; gap: 6px; }
  .ln.tx { color: var(--accent); }
  .ln.err { color: var(--bad); }
  .k { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bad { color: var(--bad); }
</style>
