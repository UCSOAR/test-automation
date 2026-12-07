<script>
  // fzf-style fuzzy history search panel for the browser terminal.
  import { fuzzyFilter } from './termUtils.js';

  let { history = [], onSelect = () => {}, onRun = () => {}, onEscape = () => {} } = $props();

  let query = $state('');
  let active = $state(0);
  let searchEl = $state();

  const matches = $derived(fuzzyFilter(query, history));

  $effect(() => {
    matches.length;
    if (active >= matches.length) active = 0;
  });

  export function focusSearch() {
    searchEl?.focus();
    searchEl?.select();
  }

  function onKey(e) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (matches.length) active = (active + 1) % matches.length;
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (matches.length) active = (active - 1 + matches.length) % matches.length;
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const hit = matches[active];
      if (!hit) return;
      if (e.shiftKey) onRun(hit.item);
      else onSelect(hit.item);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onEscape();
    }
  }

  function partsOf(text, indices) {
    if (!indices || !indices.length) return [{ text, hi: false }];
    const set = new Set(indices);
    const out = [];
    for (let i = 0; i < text.length; i++) {
      const hi = set.has(i);
      if (out.length && out[out.length - 1].hi === hi) out[out.length - 1].text += text[i];
      else out.push({ text: text[i], hi });
    }
    return out;
  }
</script>

<div class="hist">
  <div class="head">
    <input
      class="mono search"
      bind:this={searchEl}
      bind:value={query}
      onkeydown={onKey}
      placeholder="fuzzy search history (Ctrl+R)"
      aria-label="Fuzzy search command history"
    />
    <span class="muted count num">{matches.length}/{history.length}</span>
  </div>
  <div class="list" role="listbox" aria-label="Command history">
    {#each matches as m, idx}
      <button
        type="button"
        class="item mono"
        class:active={idx === active}
        onclick={() => { active = idx; onSelect(m.item); }}
        ondblclick={() => onRun(m.item)}
        title="Click to load, double-click (or Shift+Enter) to send"
      >
        {#each partsOf(m.item, m.indices) as seg}
          {#if seg.hi}<mark>{seg.text}</mark>{:else}{seg.text}{/if}
        {/each}
      </button>
    {:else}
      <div class="muted empty">{history.length ? 'No matching commands' : 'No commands sent yet'}</div>
    {/each}
  </div>
</div>

<style>
  .hist { display: grid; grid-template-rows: auto 1fr; gap: 6px; min-height: 0; height: 100%; }
  .head { display: flex; gap: 6px; align-items: center; }
  .search { flex: 1; min-width: 0; }
  .count { font-size: 11px; white-space: nowrap; }
  .list { overflow: auto; display: grid; align-content: start; gap: 2px; min-height: 0; }
  .item {
    text-align: left; padding: 3px 6px; border: 1px solid transparent; background: transparent;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 12px;
  }
  .item:hover, .item.active { background: var(--accent-soft); border-color: var(--accent); }
  .item mark { background: transparent; color: var(--accent); font-weight: 700; text-decoration: underline; }
  .empty { font-size: 12px; padding: 6px 2px; }
</style>
