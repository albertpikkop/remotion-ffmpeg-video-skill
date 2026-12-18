import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {concurrencyArgs} from './concurrency.mjs';

test('no variable: no flag, the project config decides', () => {
  assert.deepEqual(concurrencyArgs({}), []);
  assert.deepEqual(concurrencyArgs({GT_RENDER_CONCURRENCY: ''}), []);
});
test('a number from 1 to 8 becomes the flag', () => {
  assert.deepEqual(concurrencyArgs({GT_RENDER_CONCURRENCY: '1'}), ['--concurrency=1']);
  assert.deepEqual(concurrencyArgs({GT_RENDER_CONCURRENCY: '8'}), ['--concurrency=8']);
});
test('anything else is refused', () => {
  for (const v of ['0', '9', '-1', '1.5', 'two', '1 ', ' 1']) assert.equal(concurrencyArgs({GT_RENDER_CONCURRENCY: v}), null, v);
});
test('render.mjs hardcodes no concurrency; the config picks 1 under 12 GB and 2 above', () => {
  const render = readFileSync(new URL('./render.mjs', import.meta.url), 'utf8');
  assert.ok(!/--concurrency=\d/.test(render), 'render.mjs must not hardcode a concurrency');
  const config = readFileSync(new URL('../remotion.config.ts', import.meta.url), 'utf8');
  const expr = config.match(/Config\.setConcurrency\((.*)\);/)[1];
  const at = (bytes) => new Function('os', `return ${expr}`)({totalmem: () => bytes});
  assert.equal(at(8e9), 1);
  assert.equal(at(11.9e9), 1);
  assert.equal(at(12e9), 2);
  assert.equal(at(16e9), 2);
});
