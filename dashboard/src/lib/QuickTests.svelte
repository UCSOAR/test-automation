<script>
  // One-click test groups (shared by the Tests and Terminal pages).
  import { app, notify } from './store.svelte.js';
  import { api } from './api.js';

  let { compact = false } = $props();

  const groups = [
    { id: 'uart', label: 'UART', patterns: ['uart'], help: 'uart.echo (+ uart.loopback with jumper)' },
    { id: 'flash', label: 'Flash', patterns: ['flash'], help: 'flash.id, flash.read; write/erase needs the box' },
    { id: 'sensor', label: 'Sensors', patterns: ['sensor'], help: 'whoami + read on every sensor' },
    { id: 'cmd', label: 'Board commands', patterns: ['cmd'], help: 'DebugTask commands from soartest.yaml' },
    { id: 'proto', label: 'Protobuf', patterns: ['proto'], help: 'proto.* messages on the protocol UART' }
  ];
  let allowWrite = $state(false);
  let last = $state('');

  function summary(g) {
    const rs = Object.values(app.results).filter((r) => g.patterns.some((p) => r.name === p || r.name.startsWith(p + '.')));
    if (!rs.length) return null;
    const pass = rs.filter((r) => r.status === 'PASS').length;
    const fail = rs.filter((r) => r.status === 'FAIL' || r.status === 'ERROR').length;
    const run = rs.filter((r) => r.status === 'RUNNING').length;
    return { pass, fail, run, skip: rs.length - pass - fail - run };
  }

  async function go(g) {
    last = g.id;
    try {
      await api.run({ patterns: g.patterns, destructive: allowWrite, manual: false });
    } catch (e) { notify(e.message); }
  }
</script>

<div class="quick" class:compact>
  <span class="muted lbl">Quick tests</span>
  {#each groups as g}
    {@const s = summary(g)}
    <button onclick={() => go(g)} disabled={app.run.active || !app.st?.connected} title={g.help}
            class:primary={last === g.id && !app.run.active}>
      {g.label}
      {#if s}
        {#if s.run}<span class="pill RUNNING">running</span>
        {:else if s.fail}<span class="pill FAIL">{s.fail} fail</span>
        {:else if s.pass}<span class="pill PASS">{s.pass} ok</span>
        {:else}<span class="pill SKIP">skip</span>{/if}
      {/if}
    </button>
  {/each}
  <label class="row gate" title="lets flash.write / flash.erase / flash.rw and valve messages run">
    <input type="checkbox" bind:checked={allowWrite} />allow flash write/erase &amp; valves
  </label>
</div>

<style>
  .quick { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .lbl { margin-right: 4px; font-size: 13px; }
  button { display: inline-flex; gap: 6px; align-items: center; }
  .gate { font-size: 13px; margin-left: 6px; }
  .compact button { padding: 4px 9px; font-size: 13px; }
</style>
