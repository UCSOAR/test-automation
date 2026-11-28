<script>
  // Lightweight live line chart (SVG, no libraries).
  // rows: [{t, values:{ch: number}}], channels: names to draw.
  import { COLORS, fmt } from './util.js';

  let {
    rows = [],
    channels = [],
    hidden = [],
    windowS = 60,
    height = 180,
    bands = [],          // [{y, label}] horizontal limit lines
    compact = false
  } = $props();

  let w = $state(600);
  const padL = $derived(compact ? 4 : 52);
  const padR = 8, padT = 8;
  const padB = $derived(compact ? 4 : 20);

  const visible = $derived(channels.filter((c) => !hidden.includes(c)));

  const view = $derived.by(() => {
    const now = rows.length ? rows[rows.length - 1].t : Date.now() / 1000;
    const t0 = now - windowS;
    const pts = rows.filter((r) => r.t >= t0 && r.values);
    let lo = Infinity, hi = -Infinity;
    for (const r of pts) for (const c of visible) {
      const v = r.values[c];
      if (typeof v === 'number') { if (v < lo) lo = v; if (v > hi) hi = v; }
    }
    for (const b of bands) if (typeof b.y === 'number') { lo = Math.min(lo, b.y); hi = Math.max(hi, b.y); }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
    const pad = (hi - lo) * 0.08;
    return { t0, now, pts, lo: lo - pad, hi: hi + pad };
  });

  const plotW = $derived(Math.max(10, w - padL - padR));
  const plotH = $derived(Math.max(10, height - padT - padB));
  const x = (t) => padL + ((t - view.t0) / windowS) * plotW;
  const y = (v) => padT + (1 - (v - view.lo) / (view.hi - view.lo)) * plotH;

  // never draw more than ~1 point per 2 px: keeps long windows cheap to render
  const step = $derived(Math.max(1, Math.ceil(view.pts.length / Math.max(40, plotW / 2))));

  function path(ch) {
    let d = '';
    const pts = view.pts;
    for (let i = 0; i < pts.length; i += step) {
      const r = pts[i];
      const v = r.values[ch];
      if (typeof v !== 'number') continue;
      d += (d ? 'L' : 'M') + x(r.t).toFixed(1) + ' ' + y(v).toFixed(1);
    }
    return d;
  }

  // newest value of a channel: drawn as a dot, so a single sample is visible too
  function lastPoint(ch) {
    const pts = view.pts;
    for (let i = pts.length - 1; i >= 0; i--) {
      const v = pts[i].values[ch];
      if (typeof v === 'number') return { t: pts[i].t, v };
    }
    return null;
  }

  const ticks = $derived([view.hi, (view.hi + view.lo) / 2, view.lo]);
</script>

<div class="chart" bind:clientWidth={w}>
  <svg width={w} {height} role="img" aria-label={`Live chart of ${visible.join(', ')}`}>
    {#if !compact}
      {#each ticks as tk}
        <line x1={padL} x2={w - padR} y1={y(tk)} y2={y(tk)} class="grid" />
        <text x={padL - 6} y={y(tk) + 4} text-anchor="end" class="axis">{fmt(tk)}</text>
      {/each}
      <text x={padL} y={height - 4} class="axis">-{windowS}s</text>
      <text x={w - padR} y={height - 4} text-anchor="end" class="axis">now</text>
    {/if}
    {#each bands as b}
      {#if typeof b.y === 'number'}
        <line x1={padL} x2={w - padR} y1={y(b.y)} y2={y(b.y)} class="band" />
        {#if !compact}<text x={w - padR - 4} y={y(b.y) - 4} text-anchor="end" class="band-label">{b.label}</text>{/if}
      {/if}
    {/each}
    {#each channels as ch, i}
      {#if !hidden.includes(ch)}
        <path d={path(ch)} fill="none" stroke={COLORS[i % COLORS.length]} stroke-width={compact ? 1.4 : 1.8}
              stroke-linejoin="round" stroke-linecap="round" />
        {@const lp = lastPoint(ch)}
        {#if lp}<circle cx={x(lp.t)} cy={y(lp.v)} r={compact ? 1.8 : 2.6} fill={COLORS[i % COLORS.length]} />{/if}
      {/if}
    {/each}
    {#if !view.pts.length}
      <text x={w / 2} y={height / 2} text-anchor="middle" class="axis">no readings</text>
    {/if}
  </svg>
</div>

<style>
  .chart { width: 100%; min-width: 0; }
  svg { display: block; }
  .grid { stroke: var(--line); stroke-width: 1; }
  .axis { fill: var(--muted); font: 11px var(--mono); }
  .band { stroke: var(--bad); stroke-width: 1; stroke-dasharray: 5 4; }
  .band-label { fill: var(--bad); font: 11px var(--mono); }
</style>
