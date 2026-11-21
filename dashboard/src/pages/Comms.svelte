<script>
  // Communication: the UART terminal and the protobuf terminal behind one switch.
  import { app } from '../lib/store.svelte.js';
  import Terminal from './Terminal.svelte';
  import Proto from './Proto.svelte';

  function load() { try { return localStorage.getItem('soar.comms') || 'uart'; } catch { return 'uart'; } }
  let view = $state(load());
  $effect(() => { try { localStorage.setItem('soar.comms', view); } catch { /* storage blocked */ } });
</script>

<div class="page">
  <section class="panel row">
    <label class="row" for="comms-pick"><b>Interface</b></label>
    <select id="comms-pick" bind:value={view}>
      <option value="uart">UART terminal (debug port {app.st?.port || ''})</option>
      <option value="proto">Protobuf terminal ({app.st?.proto?.connected ? app.st.proto.port : 'off'})</option>
    </select>
  </section>
  {#if view === 'proto'}<Proto />{:else}<Terminal />{/if}
</div>

<style>
  .page { display: grid; gap: 14px; }
  select { min-width: 280px; }
</style>
