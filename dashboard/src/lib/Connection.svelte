<script>
  // Pick the board's debug port (and the protobuf UART) from a list. Remembered for next start.
  import { app, notify } from './store.svelte.js';
  import { api } from './api.js';

  let ports = $state([]);
  let port = $state('');
  let protoPort = $state('');
  let busy = $state(false);

  async function scan() {
    try { ports = await api.ports(); } catch { ports = [{ device: 'sim', description: 'simulated board' }]; }
  }
  scan();

  // follow what the backend is using until the user picks something
  let touched = false;
  $effect(() => {
    if (touched || !app.st) return;
    port = app.st.port || '';
    protoPort = app.st.proto?.port && app.st.proto.port !== 'none' ? app.st.proto.port : '';
  });

  async function connect() {
    busy = true;
    try {
      await api.reconnect(port || undefined, protoPort || 'none');
      notify(`Connecting to ${port || 'auto'}…`);
    } catch (e) { notify(e.message); }
    setTimeout(() => (busy = false), 1500);
  }
  const label = (p) => `${p.device}${p.description ? ' – ' + p.description.slice(0, 32) : ''}${p.st ? ' ★' : ''}`;
</script>

<div class="row conn">
  <label class="row" title="debug UART of the board (★ = ST-Link / STM32 USB)">board
    <select bind:value={port} onfocus={scan} onchange={() => (touched = true)} aria-label="Board port">
      <option value="auto">auto (first ST-Link)</option>
      {#each ports as p}<option value={p.device}>{label(p)}</option>{/each}
      {#if port && port !== 'auto' && !ports.some((p) => p.device === port)}<option value={port}>{port}</option>{/if}
    </select>
  </label>
  <label class="row" title="protocol UART for protobuf tests (optional)">proto
    <select bind:value={protoPort} onfocus={scan} onchange={() => (touched = true)} aria-label="Protobuf port">
      <option value="">off</option>
      {#each ports as p}<option value={p.device}>{label(p)}</option>{/each}
      {#if protoPort && !ports.some((p) => p.device === protoPort)}<option value={protoPort}>{protoPort}</option>{/if}
    </select>
  </label>
  <button onclick={connect} disabled={busy}>{app.st?.connected ? 'Reconnect' : 'Connect'}</button>
</div>

<style>
  .conn { gap: 8px; font-size: 13px; }
  select { max-width: 230px; }
</style>
