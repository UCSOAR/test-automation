<script>
  // Start/stop live polling and pick which sensors are read, how fast.
  import { app, sensors, save, cfgCopy } from './store.svelte.js';
  import { api } from './api.js';

  const poll = $derived(app.st?.poll || { enabled: false, rate_hz: 5, samples: 1, devices: [] });
  let rate = $state(5);
  let samples = $state(1);
  $effect(() => { rate = poll.rate_hz; samples = poll.samples; });

  async function setPoll(patch) { await api.poll(patch); }

  function toggleDev(name) {
    const on = poll.devices.includes(name);
    setPoll({ devices: on ? poll.devices.filter((d) => d !== name) : [...poll.devices, name] });
  }

  async function saveDefaults() {
    const dash = cfgCopy('dashboard', {});
    await save({ dashboard: { ...dash, rate_hz: Number(rate), samples: Number(samples), devices: poll.devices } },
      'Saved live settings');
  }
</script>

<div class="panel bar">
  <div class="row">
    {#if poll.enabled}
      <button class="primary" onclick={() => setPoll({ enabled: false })}>Stop live</button>
    {:else}
      <button class="primary" onclick={() => setPoll({ enabled: true })} disabled={!app.st?.connected}>Start live</button>
    {/if}
    <label class="row" for="rate">rate
      <input id="rate" type="number" min="0.2" max="50" step="0.5" bind:value={rate}
             onchange={() => setPoll({ rate_hz: Number(rate) })} style="width:70px" /> Hz / sensor</label>
    <label class="row" for="samples">avg
      <input id="samples" type="number" min="1" max="128" bind:value={samples}
             onchange={() => setPoll({ samples: Number(samples) })} style="width:60px" /> samples</label>
    <span class="grow"></span>
    <button onclick={saveDefaults} title="Remember rate, samples and sensors">Save as default</button>
  </div>
  <div class="row devs">
    <span class="label">read</span>
    {#each sensors() as d}
      <label class="chip" class:on={poll.devices.includes(d.name)}>
        <input type="checkbox" checked={poll.devices.includes(d.name)} onchange={() => toggleDev(d.name)} />
        {d.name}
      </label>
    {/each}
    {#if app.st?.csv_file}
      <span class="muted mono csv" title={app.st.csv_file}>saving to {app.st.csv_file.split(/[\\/]/).slice(-2).join('/')}</span>
    {/if}
  </div>
</div>

<style>
  .bar { display: grid; gap: 10px; }
  .devs { gap: 6px; }
  .chip { border: 1px solid var(--line); border-radius: 2px; padding: 2px 10px; display: flex; gap: 6px; align-items: center; cursor: pointer; }
  .chip.on { border-color: var(--accent); background: var(--accent-soft); }
  .csv { margin-left: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 50%; }
</style>
