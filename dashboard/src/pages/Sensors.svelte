<script>
  // One page for sensors: a dropdown picks "all sensors" or a single one.
  import { sensors } from '../lib/store.svelte.js';
  import AllSensors from './AllSensors.svelte';
  import SensorPage from './SensorPage.svelte';

  function load() { try { return localStorage.getItem('soar.sensor') || ''; } catch { return ''; } }
  let pick = $state(load());
  $effect(() => { try { localStorage.setItem('soar.sensor', pick); } catch { /* storage blocked */ } });
  const list = $derived(sensors());
  $effect(() => { if (pick && list.length && !list.some((d) => d.name === pick)) pick = ''; });
</script>

<div class="page">
  <section class="panel row">
    <label class="row" for="sensor-pick"><b>Sensor</b></label>
    <select id="sensor-pick" bind:value={pick}>
      <option value="">All sensors ({list.length})</option>
      {#each list as d}<option value={d.name}>{d.name}{d.part ? ` – ${d.part}` : ''}</option>{/each}
    </select>
    <span class="muted">Start live readings below; limits and alarms are on each sensor's page.</span>
  </section>
  {#if pick}
    {#key pick}<SensorPage dev={pick} />{/key}
  {:else}
    <AllSensors onOpen={(d) => (pick = d)} />
  {/if}
</div>

<style>
  .page { display: grid; gap: 14px; }
  select { min-width: 220px; }
</style>
