<script>
  import { onMount } from 'svelte';
  import { app, connectEvents, refresh, loadHistory, sensors } from './lib/store.svelte.js';
  import { api } from './lib/api.js';
  import AllSensors from './pages/AllSensors.svelte';
  import SensorPage from './pages/SensorPage.svelte';
  import Tests from './pages/Tests.svelte';
  import Terminal from './pages/Terminal.svelte';
  import Proto from './pages/Proto.svelte';

  function loadTab() {
    try { return localStorage.getItem('soar.tab') || 'sensors'; } catch { return 'sensors'; }
  }
  let tab = $state(loadTab());
  $effect(() => {
    try { localStorage.setItem('soar.tab', tab); } catch { /* storage blocked */ }
  });

  let portInput = $state('');

  onMount(async () => {
    await refresh();
    connectEvents();
    for (const d of sensors()) loadHistory(d.name);
  });

  const devTabs = $derived(sensors().map((d) => d.name));
  const failing = $derived(Object.values(app.results).filter((r) => r.status === 'FAIL' || r.status === 'ERROR').length);

  async function reconnect() {
    await api.reconnect(portInput.trim() || undefined);
  }
</script>

<header>
  <div class="brand">
    <svg width="22" height="22" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1l3 9H5z" fill="var(--accent)"/><rect x="6" y="10" width="4" height="5" fill="var(--muted)"/></svg>
    <strong>SOAR Bench</strong>
  </div>

  <div class="status row">
    {#if app.st?.connected}
      <span class="pill ok">connected</span>
      <span class="mono">{app.st.board.board} · fw {app.st.board.fw} · {app.st.port}</span>
    {:else if app.st}
      <span class="pill bad">no board</span>
      <span class="muted err" title={app.st.error}>{app.st.error}</span>
    {:else}
      <span class="pill bad">backend offline</span>
      <span class="muted">start it with <code>./sts dash</code></span>
    {/if}
    <span class="pill {app.live ? 'ok' : 'idle'}" title="live event stream">{app.live ? 'live' : 'reconnecting'}</span>
  </div>

  <div class="row reconnect">
    <input id="port" placeholder="port (COM5, sim…)" bind:value={portInput} size="14" aria-label="Serial port" />
    <button onclick={reconnect}>Reconnect</button>
  </div>
</header>

<nav aria-label="Pages">
  <button class:active={tab === 'sensors'} onclick={() => (tab = 'sensors')}>All sensors</button>
  {#each devTabs as d}
    <button class:active={tab === 'dev:' + d} onclick={() => (tab = 'dev:' + d)}>{d}</button>
  {/each}
  <span class="sep"></span>
  <button class:active={tab === 'tests'} onclick={() => (tab = 'tests')}>
    Tests
    {#if app.run.active}<span class="pill RUNNING">{app.run.done}/{app.run.total}</span>
    {:else if failing}<span class="pill FAIL">{failing}</span>{/if}
  </button>
  <button class:active={tab === 'terminal'} onclick={() => (tab = 'terminal')}>Terminal</button>
  <button class:active={tab === 'proto'} onclick={() => (tab = 'proto')}>
    Proto{#if app.st?.proto && !app.st.proto.connected}<span class="pill idle">off</span>{/if}
  </button>
</nav>

<main>
  {#if tab === 'sensors'}
    <AllSensors onOpen={(d) => (tab = 'dev:' + d)} />
  {:else if tab.startsWith('dev:')}
    {#key tab}<SensorPage dev={tab.slice(4)} />{/key}
  {:else if tab === 'tests'}
    <Tests />
  {:else if tab === 'proto'}
    <Proto />
  {:else}
    <Terminal />
  {/if}
</main>

{#if app.toast}
  <div class="toast" role="status">{app.toast}</div>
{/if}

<style>
  header {
    display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center;
    padding: 10px 16px; background: var(--panel); border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; gap: 8px; align-items: center; font-size: 16px; letter-spacing: .02em; }
  .status { flex: 1; min-width: 0; }
  .err { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  nav {
    display: flex; gap: 4px; padding: 8px 16px; overflow-x: auto; border-bottom: 1px solid var(--line);
    background: var(--panel-2); position: sticky; top: 0; z-index: 5;
  }
  nav button { border-color: transparent; background: transparent; white-space: nowrap; display: flex; gap: 6px; align-items: center; }
  nav button.active { background: var(--panel); border-color: var(--line); font-weight: 600; box-shadow: inset 0 -2px 0 var(--accent); }
  .sep { flex: 1; }
  main { padding: 16px; max-width: 1400px; margin: 0 auto; }
  .toast {
    position: fixed; bottom: 16px; right: 16px; background: var(--ink); color: var(--bg);
    padding: 10px 14px; border-radius: 8px; max-width: 420px; z-index: 20;
  }
</style>
