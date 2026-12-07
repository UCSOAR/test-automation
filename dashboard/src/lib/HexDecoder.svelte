<script>
  // Hex & Python-struct-style decoder panel for raw UART hex payloads.
  import { parseHexBytes, decodePrimitives, decodeStruct } from './termUtils.js';

  let { hexInput = $bindable('') } = $props();

  let littleEndian = $state(true);
  let structFmt = $state('<H');

  const parsed = $derived(parseHexBytes(hexInput));
  const prims = $derived(parsed.bytes ? decodePrimitives(parsed.bytes, littleEndian) : null);
  const structRes = $derived(parsed.bytes && parsed.bytes.length ? decodeStruct(parsed.bytes, structFmt) : { fields: [], error: '' });
</script>

<div class="dec">
  <div class="row">
    <input
      class="mono grow"
      bind:value={hexInput}
      placeholder="0x34 0x12 FF or deadbeef"
      aria-label="Hex bytes to decode"
    />
    <label class="endian" title="Byte order for multi-byte primitives">
      <input type="checkbox" bind:checked={littleEndian} /> LE
    </label>
  </div>

  {#if parsed.error}
    <div class="err">{parsed.error}</div>
  {:else if prims && prims.len > 0}
    <div class="meta muted num">{prims.len} byte{prims.len === 1 ? '' : 's'} · ASCII: <code class="ink">{prims.ascii}</code></div>
    <table class="tbl">
      <tbody>
        <tr><th>u8 / i8</th><td class="num">{prims.u8} / {prims.i8}</td></tr>
        {#if prims.u16 !== null}
          <tr><th>u16 / i16</th><td class="num">{prims.u16} (0x{prims.u16.toString(16).toUpperCase().padStart(4, '0')}) / {prims.i16}</td></tr>
        {/if}
        {#if prims.u32 !== null}
          <tr><th>u32 / i32</th><td class="num">{prims.u32} (0x{prims.u32.toString(16).toUpperCase().padStart(8, '0')}) / {prims.i32}</td></tr>
          <tr><th>f32</th><td class="num">{prims.f32}</td></tr>
        {/if}
      </tbody>
    </table>
    <div class="bits mono">
      {#each prims.bits.slice(0, 8) as b, idx}
        <span><small class="muted">[{idx}]</small> {b}</span>
      {/each}
      {#if prims.bits.length > 8}<span class="muted">+{prims.bits.length - 8} more</span>{/if}
    </div>

    <div class="shead">
      <span class="label">Struct</span>
      <input class="mono sfmt" bind:value={structFmt} placeholder="<HffB" aria-label="Struct format string" />
    </div>
    {#if structRes.error}
      <div class="err">{structRes.error}</div>
    {:else if structRes.fields.length}
      <table class="tbl">
        <thead><tr><th>Off</th><th>Fmt</th><th>Value</th></tr></thead>
        <tbody>
          {#each structRes.fields as f}
            <tr><td class="num muted">+{f.offset}</td><td class="mono">{f.spec}</td><td class="num">{f.value}</td></tr>
          {/each}
        </tbody>
      </table>
    {/if}
  {:else}
    <div class="muted empty">Paste hex bytes, run <code>:decode 0x...</code>, or click any cyan hex token in the terminal.</div>
  {/if}
</div>

<style>
  .dec { display: grid; gap: 6px; align-content: start; overflow: auto; min-height: 0; height: 100%; font-size: 12px; }
  .endian { display: inline-flex; gap: 3px; align-items: center; font-size: 12px; white-space: nowrap; }
  .meta { font-size: 11.5px; }
  .ink { color: var(--ink); }
  .err { color: var(--bad); font-size: 12px; }
  .tbl th { width: 64px; font-weight: 600; padding: 2px 6px; }
  .tbl td { padding: 2px 6px; word-break: break-all; }
  .bits { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 11px; background: var(--panel-2); padding: 4px 6px; border: 1px solid var(--line); }
  .shead { display: flex; gap: 6px; align-items: center; margin-top: 2px; }
  .sfmt { width: 110px; font-size: 12px; }
  .empty { padding: 4px 2px; }
</style>
