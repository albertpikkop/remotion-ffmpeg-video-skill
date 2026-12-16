// Tests that the owner's files are never replaced: `npm test` runs these with the timeline tests.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, utimesSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {datedName, promote} from './keep.mjs';
import {findBrowser} from './browser.mjs';

const py = process.platform === 'win32' ? ['py', '-3'] : ['python3'];
const runPy = (...args) => spawnSync(py[0], [...py.slice(1), ...args], {encoding: 'utf8'});
const scratch = () => mkdtempSync(join(tmpdir(), 'reel-test-'));

test('a new render is kept only by moving the old one to a dated name', () => {
  const d = scratch();
  const target = join(d, 'reel.mp4');
  writeFileSync(target, 'old');
  utimesSync(target, new Date(2026, 11, 16, 9, 5), new Date(2026, 11, 16, 9, 5));
  writeFileSync(join(d, 'reel.new.mp4'), 'new');
  const kept = promote(join(d, 'reel.new.mp4'), target);
  assert.equal(kept, join(d, 'reel-2026-12-16-0905.mp4'));
  assert.equal(readFileSync(target, 'utf8'), 'new');
  assert.equal(readFileSync(kept, 'utf8'), 'old');
  // A second old reel from the same minute gets its own name.
  writeFileSync(join(d, 'reel-x.mp4'), '');
  assert.equal(datedName(target, new Date(2026, 11, 16, 9, 5)), join(d, 'reel-2026-12-16-0905-2.mp4'));
  // An empty or missing new file never replaces the last good one.
  writeFileSync(join(d, 'reel.new.mp4'), '');
  assert.throws(() => promote(join(d, 'reel.new.mp4'), target));
  assert.equal(readFileSync(target, 'utf8'), 'new');
  rmSync(d, {recursive: true});
});

test('the test clip maker refuses the raw folder and any existing file', () => {
  const r1 = runPy('scripts/make_test_clips.py', resolve('raw'));
  assert.notEqual(r1.status, 0);
  assert.match(r1.stderr, /owner's own clips/);
  const d = scratch();
  writeFileSync(join(d, '3a.mov'), 'owner footage');
  const r2 = runPy('scripts/make_test_clips.py', d);
  assert.notEqual(r2.status, 0);
  assert.match(r2.stderr, /never replaces a file/);
  assert.equal(readFileSync(join(d, '3a.mov'), 'utf8'), 'owner footage');
  assert.deepEqual(readdirSync(d), ['3a.mov']);
  rmSync(d, {recursive: true});
});

test('prep refuses two clips that would make the same file, before making anything', () => {
  const d = scratch();
  mkdirSync(join(d, 'raw'));
  writeFileSync(join(d, 'raw', '3a.mov'), '');
  writeFileSync(join(d, 'raw', '3A.mp4'), '');
  const r = runPy('scripts/prep_clips.py', join(d, 'raw'), join(d, 'clips'));
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /would both become 3a\.mp4/i);
  assert.ok(!existsSync(join(d, 'clips')) || readdirSync(join(d, 'clips')).length === 0);
  rmSync(d, {recursive: true});
});

test('no browser installed means no browser path (render then stops instead of downloading)', () => {
  const d = scratch();
  assert.equal(findBrowser(d), null);
  rmSync(d, {recursive: true});
});
