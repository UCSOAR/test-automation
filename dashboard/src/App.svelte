<script>
  import { onMount } from 'svelte';
  import { app, connectEvents, refresh, loadHistory, sensors } from './lib/store.svelte.js';
  import Home from './pages/Home.svelte';
  import Sensors from './pages/Sensors.svelte';
  import Comms from './pages/Comms.svelte';
  import Tests from './pages/Tests.svelte';
  import Connection from './lib/Connection.svelte';

  const TABS = [
    { id: 'home', label: 'Run tests' },
    { id: 'sensors', label: 'Sensors' },
    { id: 'comms', label: 'Communication' },
    { id: 'settings', label: 'Test settings' }
  ];

  function loadTab() {
    try {
      const t = localStorage.getItem('soar.tab');
      return TABS.some((x) => x.id === t) ? t : 'home';
    } catch { return 'home'; }
  }
  let tab = $state(loadTab());
  $effect(() => {
    try { localStorage.setItem('soar.tab', tab); } catch { /* storage blocked */ }
  });

  onMount(async () => {
    await refresh();
    connectEvents();
    for (const d of sensors()) loadHistory(d.name);
  });

  const failing = $derived(Object.values(app.results).filter((r) => r.status === 'FAIL' || r.status === 'ERROR').length);
</script>

<header>
  <b class="brand">soar-test</b>
  <div class="status">
    {#if app.st?.connected}
      <span class="pill ok">connected</span>
      <span class="mono">{app.st.board.board}, fw {app.st.board.fw}, {app.st.port}</span>
    {:else if app.st}
      <span class="pill bad">not connected</span>
      <span class="muted err" title={app.st.error}>{app.st.error}</span>
    {:else}
      <span class="pill bad">backend not running</span>
      <span class="muted">start it with <code>./sts</code></span>
    {/if}
    {#if !app.live}<span class="pill warn">reconnecting</span>{/if}
  </div>
  <Connection />
</header>

<nav aria-label="Pages">
  {#each TABS as t}
    <button class:active={tab === t.id} onclick={() => (tab = t.id)}>
      {t.label}
      {#if t.id === 'home'}
        {#if app.run.active}<span class="pill RUNNING">({app.run.done}/{app.run.total})</span>
        {:else if failing}<span class="pill FAIL">({failing} failed)</span>{/if}
      {/if}
    </button>
  {/each}
</nav>

<main>
  {#if tab === 'sensors'}
    <Sensors />
  {:else if tab === 'comms'}
    <Comms />
  {:else if tab === 'settings'}
    <Tests />
  {:else}
    <Home />
  {/if}
</main>

{#if app.toast}
  <div class="toast" role="status">{app.toast}</div>
{/if}

<style>
  header {
    display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center;
    padding: 6px 12px; background: var(--panel); border-bottom: 1px solid var(--line);
  }
  .brand { font-family: var(--mono); font-size: 14px; }
  .status { flex: 1; min-width: 0; display: flex; gap: 8px; align-items: center; }
  .err { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  nav {
    display: flex; gap: 0; padding: 0 12px; overflow-x: auto; border-bottom: 1px solid var(--line);
    background: var(--bg); position: sticky; top: 0; z-index: 5;
  }
  nav button { border: 1px solid transparent; border-bottom: 0; border-radius: 0; background: transparent;
    white-space: nowrap; display: flex; gap: 6px; align-items: center; padding: 6px 14px; margin-bottom: -1px; }
  nav button.active { background: var(--panel); border-color: var(--line); border-bottom: 1px solid var(--panel); }
  main { padding: 12px; max-width: 1400px; margin: 0 auto; }
  .toast {
    position: fixed; bottom: 12px; right: 12px; background: var(--ink); color: var(--bg);
    padding: 6px 10px; max-width: 420px; z-index: 20; font-size: 12px;
  }
</style>
