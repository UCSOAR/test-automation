<script>
  // One button: runs every test the board has, gated ones included (asks once if any).
  import { app, notify } from './store.svelte.js';
  import { api } from './api.js';

  const gated = $derived((app.st?.cases || []).filter((c) => (c.flags || []).length).map((c) => c.name));

  async function go() {
    if (gated.length && !confirm(`Run all tests? ${gated.length} of them change the board ` +
        `(erase flash, reset, move valves, send CAN):\n\n${gated.join('\n')}`)) return;
    try {
      await api.run({ patterns: [], all: true, destructive: true, manual: true, slow: true });
    } catch (e) { notify(e.message); }
  }
</script>

{#if app.run.active}
  <button class="danger" onclick={() => api.stop()}>Stop</button>
  <progress max={app.run.total || 1} value={app.run.done}></progress>
  <span class="num">{app.run.done} / {app.run.total}</span>
{:else}
  <button class="primary" onclick={go} disabled={!app.st?.connected}>Run tests</button>
{/if}

<style>
  progress { width: 160px; height: 12px; }
</style>
