<script>
  // Expanded SOAR serial terminal: colorized RX/TX, LCP+Tab completion, fzf history,
  // COM-port release, tagging, hex/struct decoder, and per-component log integration.
  import { app, notify, uartLines, uartCount, clearLines, refresh } from '../lib/store.svelte.js';
  import { api } from '../lib/api.js';
  import { clock, downloadText } from '../lib/util.js';
  import { stripAnsi, tokenizeTelemetry, tabComplete, pushHistory } from '../lib/termUtils.js';
  import TermHistory from '../lib/TermHistory.svelte';
  import HexDecoder from '../lib/HexDecoder.svelte';

  const HIST_KEY = 'soartest.term.history.v1';
  function loadHistory() {
    try {
      const parsed = JSON.parse(localStorage.getItem(HIST_KEY) || '[]');
      return Array.isArray(parsed) ? parsed.filter((x) => typeof x === 'string').slice(0, 500) : [];
    } catch { return []; }
  }
  function saveHistory(h) {
    try { localStorage.setItem(HIST_KEY, JSON.stringify(h.slice(0, 500))); } catch { /* ignore quota */ }
  }

  let line = $state('');
  let inputEl = $state();
  let box = $state();
  let historyRef = $state();

  let history = $state(loadHistory());
  let hpos = $state(-1);
  let draft = '';

  // Tab-completion state
  let compMatches = $state([]);
  let compCycle = $state(null);

  // View & control toggles
  let filterText = $state('');
  let filterTag = $state('');
  let hideProfiler = $state(true);
  let localEcho = $state(true);
  let expanded = $state(false);
  let sideTab = $state('history'); // 'history' | 'tags' | 'decoder' | ''
  let hexInput = $state('');

  // Quick tag form in Tags tab
  let newTagLabel = $state('');
  let newTagNote = $state('');

  // Local system notices (e.g. :help, :echo, :discover) interleaved by timestamp
  let localNotices = $state([]);
  function addNotice(text) {
    localNotices = [...localNotices.slice(-100), { id: -Date.now() - Math.random(), dir: '#', text, t: Date.now() / 1000, local: true }];
  }

  // Display Freeze (distinct from COM port release)
  let frozenOn = $state(false);
  let frozen = $state([]);
  let frozenAt = 0;

  // Map line_id -> tags attached to that line
  const tagsByLine = $derived.by(() => {
    const map = new Map();
    for (const tg of app.tags || []) {
      if (tg.line_id !== null && tg.line_id !== undefined) {
        if (!map.has(tg.line_id)) map.set(tg.line_id, []);
        map.get(tg.line_id).push(tg);
      }
    }
    return map;
  });

  const tagLabels = $derived([...new Set((app.tags || []).map((t) => t.label))].sort());

  // Combine UART lines, standalone tag bookmarks, and local notices
  const live = $derived.by(() => {
    const raw = uartLines(1200);
    const bookmarks = (app.tags || [])
      .filter((tg) => tg.line_id === null || tg.line_id === undefined)
      .map((tg) => ({
        id: `tag-${tg.id}`,
        dir: '#',
        text: `[TAG:${tg.label}] ${tg.line || '(bookmark)'}`,
        t: tg.t,
        component: tg.component,
        bookmarkTag: tg.label,
      }));
    const merged = [...raw, ...bookmarks, ...localNotices];
    merged.sort((a, b) => (a.t || 0) - (b.t || 0));
    return merged.slice(-800);
  });

  const filtered = $derived.by(() => {
    const src = frozenOn ? frozen : live;
    const f = filterText.trim().toLowerCase();
    return src.filter((l) => {
      if (hideProfiler && l.profiler) return false;
      if (!localEcho && l.dir === '>') return false;
      if (filterTag) {
        const lineTags = tagsByLine.get(l.id) || [];
        const has = l.bookmarkTag === filterTag || lineTags.some((t) => t.label === filterTag);
        if (!has) return false;
      }
      if (f) {
        const hay = `${l.text || ''} ${l.component || ''}`.toLowerCase();
        if (!hay.includes(f)) return false;
      }
      return true;
    });
  });

  const newSinceFreeze = $derived(frozenOn ? uartLines(3000).filter((l) => l.t > frozenAt).length : 0);

  function toggleFreeze() {
    if (!frozenOn) {
      frozen = live;
      frozenAt = live.length ? live[live.length - 1].t : Date.now() / 1000;
    }
    frozenOn = !frozenOn;
  }

  $effect(() => {
    filtered.length;
    if (!frozenOn && box && box.scrollHeight - box.scrollTop - box.clientHeight < 90) {
      queueMicrotask(() => (box.scrollTop = box.scrollHeight));
    }
  });

  const pad = (n, w = 2) => String(n).padStart(w, '0');
  function stamp(t) {
    const d = new Date(t * 1000);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
      `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
  }
  const csvCell = (v) => `"${String(v).replace(/"/g, '""')}"`;

  function saveCsv() {
    const lines = uartLines();
    if (!lines.length) { notify('Nothing to save yet'); return; }
    const rows = [
      'time,direction,component,text',
      ...lines.map((l) =>
        [stamp(l.t), l.dir === '>' ? 'sent' : 'received', l.component || '', stripAnsi(l.text)].map(csvCell).join(',')
      ),
    ];
    const now = stamp(Date.now() / 1000).replace(/[: ]/g, '-').replace(/\.\d+$/, '');
    downloadText(`terminal_${now}.csv`, rows.join('\r\n') + '\r\n', 'text/csv');
    notify(`Saved ${lines.length} lines`);
  }

  function clearDisplay() {
    clearLines();
    frozen = [];
    localNotices = [];
  }

  async function pausePort() {
    try {
      await api.pause();
      addNotice('[PORT PAUSED] COM handle released — safe to flash.');
      await refresh();
    } catch (e) { notify(e.message); }
  }

  async function resumePort() {
    try {
      await api.resume();
      addNotice('[PORT RESUMED] COM handle reopened.');
      await refresh();
    } catch (e) { notify(e.message); }
  }

  async function runDiscover() {
    try {
      const r = await api.discover();
      addNotice(`[SYSTEM] Command list synced (${r.commands.length} commands, +${r.added} new).`);
      await refresh();
    } catch (e) { notify(e.message); }
  }

  function openDecoder(hex) {
    hexInput = hex;
    sideTab = 'decoder';
  }

  async function tagLine(l) {
    const label = prompt('Tag label for this line:', 'mark');
    if (!label || !label.trim()) return;
    try {
      await api.tag({ label: label.trim(), line_id: typeof l.id === 'number' ? l.id : null, line: stripAnsi(l.text), component: l.component || null });
      notify(`Tagged [${label.trim()}]`);
    } catch (e) { notify(e.message); }
  }

  async function addQuickTag() {
    const label = newTagLabel.trim();
    if (!label) return;
    try {
      await api.tag({ label, line: newTagNote.trim() });
      newTagLabel = '';
      newTagNote = '';
      notify(`Added tag [${label}]`);
    } catch (e) { notify(e.message); }
  }

  const HELP_LINES = [
    '--- Terminal Controls ---',
    '  :p, :pause             Release COM port handle (safe to flash)',
    '  :r, :resume            Reopen COM port handle',
    '  :e, :echo              Toggle local echo of sent commands',
    '  :c, :cls, :clear       Clear terminal display',
    '  :discover              Re-scrape board commands via "h"',
    '  :tag <label> [note]    Tag last line (or add bookmark with note)',
    '  :decode <hex>          Open Hex / Struct Decoder with bytes',
    '  :h, :help              Show this control menu',
    '  Tab                    Complete to common prefix, Tab again to cycle',
    '  Ctrl+R                 Focus fzf-style fuzzy history search',
  ];

  async function handleControl(cmd) {
    const parts = cmd.split(/\s+/);
    const head = parts[0].toLowerCase();
    const rest = cmd.slice(parts[0].length).trim();

    if (head === ':h' || head === ':help') {
      for (const h of HELP_LINES) addNotice(h);
      return true;
    }
    if (head === ':c' || head === ':cls' || head === ':clear') {
      clearDisplay();
      return true;
    }
    if (head === ':e' || head === ':echo') {
      localEcho = !localEcho;
      addNotice(`[TERMINAL] Local echo ${localEcho ? 'ENABLED' : 'DISABLED'}`);
      return true;
    }
    if (head === ':p' || head === ':pause') {
      await pausePort();
      return true;
    }
    if (head === ':r' || head === ':resume') {
      await resumePort();
      return true;
    }
    if (head === ':discover') {
      await runDiscover();
      return true;
    }
    if (head === ':decode') {
      openDecoder(rest);
      return true;
    }
    if (head === ':tag') {
      const label = parts[1];
      if (!label) { addNotice('Usage: :tag <label> [optional note]'); return true; }
      const note = parts.slice(2).join(' ').trim();
      if (note) {
        await api.tag({ label, line: note });
      } else {
        const last = uartLines(1)[0];
        await api.tag({
          label,
          line_id: last && typeof last.id === 'number' ? last.id : null,
          line: last ? stripAnsi(last.text) : '',
          component: last?.component || null,
        });
      }
      notify(`Tagged [${label}]`);
      return true;
    }
    return false;
  }

  async function send(text = line) {
    const t = String(text ?? '').trim();
    if (!t) return;
    compMatches = [];
    compCycle = null;

    if (t.startsWith(':')) {
      try {
        const handled = await handleControl(t);
        if (handled) {
          history = pushHistory(history, t);
          saveHistory(history);
          hpos = -1;
          if (text === line) line = '';
          return;
        }
      } catch (e) { notify(e.message); return; }
    }

    try {
      await api.send(t);
      history = pushHistory(history, t);
      saveHistory(history);
      hpos = -1;
      if (text === line) line = '';
    } catch (e) { notify(e.message); }
  }

  function onInput(e) {
    compMatches = [];
    compCycle = null;
    hpos = -1;
  }

  function keys(e) {
    if (e.ctrlKey && e.key.toLowerCase() === 'r') {
      e.preventDefault();
      sideTab = 'history';
      queueMicrotask(() => historyRef?.focusSearch());
      return;
    }
    if (e.ctrlKey && e.key.toLowerCase() === 'l') {
      e.preventDefault();
      clearDisplay();
      return;
    }
    if (e.key === 'Tab') {
      e.preventDefault();
      const cmds = app.st?.commands || [];
      const res = tabComplete(line, cmds, compCycle);
      line = res.value;
      compMatches = res.matches.length > 1 ? res.matches : [];
      compCycle = res.cycleState;
      return;
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      send();
    } else if (e.key === 'ArrowUp' && history.length) {
      e.preventDefault();
      if (hpos === -1) draft = line;
      hpos = Math.min(hpos + 1, history.length - 1);
      line = history[hpos];
      compMatches = [];
      compCycle = null;
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      hpos = Math.max(hpos - 1, -1);
      line = hpos < 0 ? draft : history[hpos];
      compMatches = [];
      compCycle = null;
    } else if (e.key === 'Escape') {
      compMatches = [];
      compCycle = null;
    }
  }

  const logDirShort = $derived(app.st?.log_dir ? app.st.log_dir.split(/[\\/]/).slice(-2).join('/') : 'debug_log/');
  const portPaused = $derived(Boolean(app.st?.port_paused));
</script>

<div class="page">
  <div class="bar">
    <input class="flt" bind:value={filterText} placeholder="filter text / component" aria-label="Filter terminal lines" />
    <select bind:value={filterTag} aria-label="Filter by tag">
      <option value="">all tags</option>
      {#each tagLabels as lbl}<option value={lbl}>#{lbl}</option>{/each}
    </select>
    <label class="chk" title="Profiler tables are still intercepted into the Profiler section above and profiler.log">
      <input type="checkbox" bind:checked={hideProfiler} /> hide profiler
    </label>
    <label class="chk"><input type="checkbox" bind:checked={localEcho} /> echo</label>
    <span class="grow"></span>
    <span class="muted logdir mono" title={app.st?.log_dir || ''}>{logDirShort}</span>
    {#if portPaused}
      <button class="primary" onclick={resumePort} disabled={!app.st?.connected}>Resume Port</button>
    {:else}
      <button onclick={pausePort} disabled={!app.st?.connected} title="Release COM port handle so CubeIDE can flash (:p)">Pause Port</button>
    {/if}
    <button onclick={toggleFreeze} class:primary={frozenOn}>{frozenOn ? `Unfreeze (${newSinceFreeze})` : 'Freeze'}</button>
    <button onclick={runDiscover} disabled={!app.st?.connected || portPaused} title="Scrape board commands via 'h'">Discover</button>
    <button onclick={saveCsv} disabled={!uartCount()}>CSV</button>
    <button onclick={clearDisplay}>Clear</button>
    <button onclick={() => (expanded = !expanded)}>{expanded ? 'Compact' : 'Expand'}</button>
    <span class="tabs" role="tablist">
      <button role="tab" class:on={sideTab === 'history'} onclick={() => (sideTab = sideTab === 'history' ? '' : 'history')}>History</button>
      <button role="tab" class:on={sideTab === 'tags'} onclick={() => (sideTab = sideTab === 'tags' ? '' : 'tags')}>Tags{app.tags.length ? ` (${app.tags.length})` : ''}</button>
      <button role="tab" class:on={sideTab === 'decoder'} onclick={() => (sideTab = sideTab === 'decoder' ? '' : 'decoder')}>Decoder</button>
    </span>
  </div>

  <div class="workspace" class:with-side={Boolean(sideTab)} class:expanded>
    <div class="term" bind:this={box} role="log" aria-live="off">
      {#each filtered as l (l._uid ?? l.id ?? `${l.t}-${l.text}`)}
        {@const ltags = tagsByLine.get(l.id) || []}
        <div class="ln" class:tx={l.dir === '>'} class:sys={l.dir === '#'}>
          <span class="t">{clock(l.t)}</span>
          <span class="body">
            {#if l.component}<span class="comp">[{l.component}]</span>{/if}
            <span class="dir">{l.dir}</span>
            {#each tokenizeTelemetry(l.text) as tok}
              {#if tok.type === 'hex'}
                <button type="button" class="tok hex" onclick={() => openDecoder(tok.text)} title="Inspect {tok.text} in Hex Decoder">{tok.text}</button>
              {:else if tok.type !== 'plain'}
                <span class="tok {tok.type}">{tok.text}</span>
              {:else}
                {tok.text}
              {/if}
            {/each}
            {#each ltags as tg}<span class="tbadge">#{tg.label}</span>{/each}
          </span>
          {#if typeof l.id === 'number' && l.id > 0}
            <button type="button" class="tagbtn" onclick={() => tagLine(l)} title="Tag this line">+tag</button>
          {/if}
        </div>
      {:else}
        <div class="muted empty">No lines yet. Type a command below or <code>:h</code> for terminal controls.</div>
      {/each}
    </div>

    {#if sideTab}
      <aside class="side">
        {#if sideTab === 'history'}
          <TermHistory
            bind:this={historyRef}
            {history}
            onSelect={(cmd) => { line = cmd; inputEl?.focus(); }}
            onRun={(cmd) => { send(cmd); inputEl?.focus(); }}
            onEscape={() => inputEl?.focus()}
          />
        {:else if sideTab === 'tags'}
          <div class="tags-pane">
            <div class="row">
              <input class="mono grow" bind:value={newTagLabel} placeholder="label" aria-label="Tag label" />
              <button onclick={addQuickTag} disabled={!newTagLabel.trim()}>Add</button>
            </div>
            <input class="mono" bind:value={newTagNote} placeholder="optional note" aria-label="Tag note" onkeydown={(e) => e.key === 'Enter' && addQuickTag()} />
            <div class="tag-list">
              {#each [...(app.tags || [])].reverse() as tg}
                <button type="button" class="tag-row" onclick={() => (filterTag = filterTag === tg.label ? '' : tg.label)}>
                  <span class="tbadge">#{tg.label}</span>
                  <span class="muted num">{clock(tg.t)}</span>
                  <span class="mono snip">{tg.line || '(bookmark)'}</span>
                </button>
              {:else}
                <div class="muted empty">No tags yet. Click <code>+tag</code> on any line or run <code>:tag label</code>.</div>
              {/each}
            </div>
          </div>
        {:else if sideTab === 'decoder'}
          <HexDecoder bind:hexInput />
        {/if}
      </aside>
    {/if}
  </div>

  {#if compMatches.length > 1}
    <div class="compbar mono">
      <span class="muted">Tab:</span>
      {#each compMatches.slice(0, 24) as m}
        <button
          type="button"
          class="cand"
          class:active={m === line}
          onclick={() => { line = m; compMatches = []; compCycle = null; inputEl?.focus(); }}
        >{m}</button>
      {/each}
      {#if compMatches.length > 24}<span class="muted">+{compMatches.length - 24} more</span>{/if}
    </div>
  {/if}

  {#if app.link}
    {@const L = app.link}
    <div class="rate num" class:hot={(L.rx_pct ?? 0) > 80 || (L.tx_pct ?? 0) > 80}
         title="bytes per second over the last 2 s; 8N1 = 10 bits per byte">
      {#if portPaused}<span class="paused-pill">PORT PAUSED</span> · {/if}
      TX {L.tx_bps} B/s{#if L.tx_pct !== null} ({L.tx_pct}%){/if} · RX {L.rx_bps} B/s{#if L.rx_pct !== null} ({L.rx_pct}%){/if}
      {#if L.baud} of {L.baud} baud ({L.capacity_bps} B/s) · {L.tx_gap_ms} ms gap{:else} · simulator{/if}
      · {L.tx_lines} sent, {L.rx_lines} received
    </div>
  {/if}

  <div class="in">
    <input
      class="mono"
      bind:this={inputEl}
      bind:value={line}
      oninput={onInput}
      onkeydown={keys}
      placeholder={portPaused ? 'port paused — type :r or click Resume Port' : 'command (Tab complete, ↑↓ history, Ctrl+R fuzzy search, :h controls)'}
      aria-label="Command"
      disabled={!app.st?.connected}
    />
    <button class="primary" onclick={() => send()} disabled={!app.st?.connected}>Send</button>
  </div>
</div>

<style>
  .page { display: grid; gap: 6px; }
  .bar {
    display: flex; gap: 6px; align-items: center; flex-wrap: wrap;
    padding: 5px 8px; background: var(--panel); border: 1px solid var(--line); font-size: 12px;
  }
  .flt { width: 165px; }
  .chk { display: inline-flex; gap: 4px; align-items: center; white-space: nowrap; }
  .logdir { font-size: 11px; max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tabs { display: inline-flex; }
  .tabs button { border-radius: 0; padding: 2px 8px; }
  .tabs button + button { border-left: 0; }
  .tabs button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }

  .workspace { display: grid; grid-template-columns: 1fr; gap: 6px; height: 380px; }
  .workspace.expanded { height: 68vh; min-height: 480px; }
  .workspace.with-side { grid-template-columns: minmax(0, 1fr) 320px; }
  @media (max-width: 900px) {
    .workspace.with-side { grid-template-columns: 1fr; height: auto; }
    .workspace.with-side .term { height: 320px; }
    .workspace.with-side .side { height: 260px; }
  }

  .term {
    background: var(--panel); border: 1px solid var(--line); padding: 6px 8px;
    overflow: auto; font: 12.5px/1.42 var(--mono); min-height: 0;
  }
  .side {
    background: var(--panel); border: 1px solid var(--line); padding: 8px;
    min-height: 0; overflow: hidden;
  }

  .ln { display: grid; grid-template-columns: 88px 1fr auto; gap: 6px; align-items: baseline; white-space: pre-wrap; word-break: break-word; }
  .ln:hover { background: var(--panel-2); }
  .t { color: var(--muted); font-size: 11.5px; }
  .tx .body { color: var(--accent); }
  .sys .body { color: var(--muted); font-style: italic; }
  .dir { color: var(--muted); margin-right: 4px; }
  .comp { color: var(--c4); font-size: 11px; margin-right: 5px; }

  .tok.err { color: var(--bad); font-weight: 700; }
  .tok.warn { color: var(--warn); font-weight: 700; }
  .tok.ok { color: var(--ok); font-weight: 700; }
  .tok.hex {
    color: var(--c1); background: transparent; border: 0; padding: 0;
    font: inherit; text-decoration: underline dotted; cursor: pointer;
  }
  .tok.hex:hover { background: var(--accent-soft); }

  .tagbtn {
    opacity: 0; font-size: 10.5px; padding: 0 4px; border-color: transparent;
    background: transparent; color: var(--muted);
  }
  .ln:hover .tagbtn, .tagbtn:focus-visible { opacity: 1; border-color: var(--line); }
  .tbadge {
    display: inline-block; margin-left: 5px; padding: 0 5px; font-size: 10.5px;
    background: var(--accent-soft); color: var(--accent); border: 1px solid var(--line);
  }

  .tags-pane { display: grid; grid-template-rows: auto auto 1fr; gap: 6px; height: 100%; min-height: 0; }
  .tag-list { overflow: auto; display: grid; align-content: start; gap: 3px; min-height: 0; }
  .tag-row {
    display: flex; gap: 6px; align-items: center; text-align: left; padding: 3px 5px;
    background: transparent; border: 1px solid var(--line); font-size: 11.5px;
  }
  .tag-row:hover { background: var(--accent-soft); }
  .snip { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }

  .compbar {
    display: flex; flex-wrap: wrap; gap: 4px; align-items: center;
    padding: 4px 8px; background: var(--panel-2); border: 1px solid var(--line); font-size: 12px;
  }
  .cand { padding: 1px 6px; font-size: 12px; background: var(--panel); }
  .cand.active { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }

  .rate { font-size: 12px; color: var(--muted); }
  .rate.hot { color: var(--bad); }
  .paused-pill { color: var(--warn); font-weight: 700; }
  .in { display: flex; gap: 6px; }
  .in input { flex: 1; }
  .empty { font-size: 12px; padding: 6px 2px; }
</style>
