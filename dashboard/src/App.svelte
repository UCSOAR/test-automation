<script>
  import { onMount } from 'svelte';
  import { app, connectEvents, refresh, loadHistory, sensors } from './lib/store.svelte.js';
  import Home from './pages/Home.svelte';
  import Plots from './pages/Plots.svelte';
  import Term from './pages/Term.svelte';
  import Profiler from './pages/Profiler.svelte';
  import Connection from './lib/Connection.svelte';


  onMount(async () => {
    await refresh();
    connectEvents();
    for (const d of sensors()) loadHistory(d.name);
  });

</script>

<header>
  <b class="brand">soar-test</b>
  <span class="status">
    {#if app.st?.connected}<span class="pill ok">connected</span> <span class="muted">{app.st.port}</span>
    {:else if app.st}<span class="pill bad">not connected</span>
    {:else}<span class="pill bad">backend not running</span>{/if}
  </span>
  <span class="grow"></span>
  <Connection />
</header>

<main>
  <section>
    <h2>Tests</h2>
    <Home />
  </section>
  <section>
    <h2>Sensors</h2>
    <Plots />
  </section>
  <section>
    <h2>Profiler</h2>
    <Profiler />
  </section>
  <section>
    <h2>Terminal</h2>
    <Term />
  </section>
</main>

{#if app.live === false}
  <div class="down" role="alert">soar-test is not running: start <code>./sts</code> again. This page reconnects by itself.</div>
{/if}
{#if app.toast}
  <div class="toast" role="status">{app.toast}</div>
{/if}

<style>
  header {
    display: flex; gap: 12px; align-items: center; white-space: nowrap;
    padding: 6px 12px; background: var(--panel); border-bottom: 1px solid var(--line);
    position: sticky; top: 0; z-index: 5;
  }
  .brand { font-family: var(--mono); font-size: 14px; }
  .status { display: flex; gap: 6px; align-items: center; overflow: hidden; text-overflow: ellipsis; }
  main { padding: 12px; max-width: 1400px; margin: 0 auto; display: grid; gap: 22px; }
  section { display: grid; gap: 6px; }
  .down { position: fixed; top: 0; left: 0; right: 0; z-index: 20; padding: 8px 16px;
    background: #7a1f1f; color: #fff; text-align: center; }
  .toast {
    position: fixed; bottom: 12px; right: 12px; background: var(--ink); color: var(--bg);
    padding: 6px 10px; max-width: 420px; z-index: 20; font-size: 12px;
  }
</style>
