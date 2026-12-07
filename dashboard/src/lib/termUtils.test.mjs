import test from 'node:test';
import assert from 'node:assert/strict';

import {
  stripAnsi,
  tokenizeTelemetry,
  longestCommonPrefix,
  tabComplete,
  pushHistory,
  fuzzyFilter,
  parseHexBytes,
  decodePrimitives,
  decodeStruct,
} from './termUtils.js';

test('stripAnsi and tokenizeTelemetry classify SOAR tokens cleanly', () => {
  assert.equal(stripAnsi('\x1b[1;31mERR_I2C\x1b[0m'), 'ERR_I2C');
  const tokens = tokenizeTelemetry('\x1b[32mHAL_OK\x1b[0m addr=0xDEADBEEF WARN ERR_SPI FAIL');
  const byType = tokens.filter((t) => t.type !== 'plain').map((t) => [t.type, t.text]);
  assert.deepEqual(byType, [
    ['ok', 'HAL_OK'],
    ['hex', '0xDEADBEEF'],
    ['warn', 'WARN'],
    ['err', 'ERR_SPI'],
    ['err', 'FAIL'],
  ]);
});

test('longestCommonPrefix and tabComplete complete to branching point then cycle', () => {
  const cmds = ['baro', 'bq_cells', 'bq_connect', 'bq_current'];
  assert.equal(longestCommonPrefix(['bq_cells', 'bq_connect', 'bq_current']), 'bq_c');

  // First Tab on "bq" completes to LCP "bq_c" without picking one yet
  const r1 = tabComplete('bq', cmds, null);
  assert.equal(r1.value, 'bq_c');
  assert.deepEqual(r1.matches, ['bq_cells', 'bq_connect', 'bq_current']);

  // Second Tab cycles through matches
  const r2 = tabComplete(r1.value, cmds, r1.cycleState);
  assert.equal(r2.value, 'bq_cells');
  const r3 = tabComplete(r2.value, cmds, r2.cycleState);
  assert.equal(r3.value, 'bq_connect');
  const r4 = tabComplete(r3.value, cmds, r3.cycleState);
  assert.equal(r4.value, 'bq_current');
  const r5 = tabComplete(r4.value, cmds, r4.cycleState);
  assert.equal(r5.value, 'bq_cells');
});

test('pushHistory deduplicates consecutive duplicates only', () => {
  let h = [];
  h = pushHistory(h, 'sysinfo');
  h = pushHistory(h, 'sysinfo');
  assert.deepEqual(h, ['sysinfo']);
  h = pushHistory(h, 'baro1');
  h = pushHistory(h, 'sysinfo');
  assert.deepEqual(h, ['sysinfo', 'baro1', 'sysinfo']);
});

test('fuzzyFilter scores tighter subsequence matches higher with indices', () => {
  const res = fuzzyFilter('bqc', ['baro_quick_check', 'bq_cells', 'sysinfo']);
  assert.equal(res.length, 2);
  assert.equal(res[0].item, 'bq_cells');
  assert.deepEqual(res[0].indices, [0, 1, 3]);
});

test('parseHexBytes, decodePrimitives, and decodeStruct handle valid and malformed inputs', () => {
  const ok = parseHexBytes('0x34 0x12 FF');
  assert.equal(ok.error, '');
  assert.deepEqual(Array.from(ok.bytes), [0x34, 0x12, 0xff]);

  const primLE = decodePrimitives(ok.bytes, true);
  assert.equal(primLE.u16, 0x1234);
  const primBE = decodePrimitives(ok.bytes, false);
  assert.equal(primBE.u16, 0x3412);

  const st = decodeStruct(ok.bytes, '<HB');
  assert.equal(st.error, '');
  assert.deepEqual(
    st.fields.map((f) => f.value),
    [0x1234, 0xff]
  );

  // Odd-length hex and truncated struct return clean errors
  const odd = parseHexBytes('abc');
  assert.equal(odd.bytes, null);
  assert.ok(odd.error.length > 0);

  const shortSt = decodeStruct(ok.bytes, '<I');
  assert.ok(shortSt.error.length > 0);
});
