export const COLORS = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)', 'var(--c6)'];

export function fmt(v) {
  if (typeof v !== 'number') return v === undefined || v === null ? '–' : String(v);
  if (Number.isInteger(v)) return Math.abs(v) > 9 ? `${v}` : String(v);
  const a = Math.abs(v);
  return a >= 1000 ? v.toFixed(1) : a >= 1 ? v.toFixed(3) : v.toFixed(4);
}

export function clock(t) {
  const d = new Date(t * 1000);
  return d.toLocaleTimeString([], { hour12: false }) + '.' + String(d.getMilliseconds()).padStart(3, '0');
}

export function stats(xs) {
  const n = xs.length;
  if (!n) return { n: 0 };
  let min = Infinity, max = -Infinity, sum = 0;
  for (const x of xs) { if (x < min) min = x; if (x > max) max = x; sum += x; }
  const mean = sum / n;
  let v = 0;
  for (const x of xs) v += (x - mean) ** 2;
  return { n, min, max, mean, std: Math.sqrt(v / n) };
}

// Is `value` outside an alarm band {min, max}? (either bound optional)
export function outOfBand(value, band) {
  if (!band || typeof value !== 'number') return false;
  const lo = band.min === '' || band.min === undefined || band.min === null ? -Infinity : Number(band.min);
  const hi = band.max === '' || band.max === undefined || band.max === null ? Infinity : Number(band.max);
  return value < lo || value > hi;
}

export function splitList(s) {
  return String(s || '').split(',').map((x) => x.trim()).filter(Boolean);
}

export function downloadText(name, text, type = 'text/plain') {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
