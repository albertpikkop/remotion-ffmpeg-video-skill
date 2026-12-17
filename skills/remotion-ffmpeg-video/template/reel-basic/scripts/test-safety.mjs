// Tests that the owner's files are never replaced: `npm test` runs these with the timeline tests.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, utimesSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {candidateName, processAlive, promote, withLock} from './keep.mjs';
import {findBrowser} from './browser.mjs';
import {decodeAll} from './decode.mjs';

const py = process.platform === 'win32' ? ['py', '-3'] : ['python3'];
const runPy = (...args) => spawnSync(py[0], [...py.slice(1), ...args], {encoding: 'utf8'});
const scratch = () => mkdtempSync(join(tmpdir(), 'reel-test-'));

test('a new render is kept only by keeping the old one under a dated name', () => {
  const d = scratch();
  const target = join(d, 'reel.mp4');
  writeFileSync(target, 'old');
  utimesSync(target, new Date(2026, 11, 16, 9, 5), new Date(2026, 11, 16, 9, 5));
  const fresh = candidateName(target);
  writeFileSync(fresh, 'new');
  const kept = promote(fresh, target);
  assert.equal(kept, join(d, 'reel-2026-12-16-0905.mp4'));
  assert.equal(readFileSync(target, 'utf8'), 'new');
  assert.equal(readFileSync(kept, 'utf8'), 'old');
  // A second old reel from the same minute gets its own name; nothing is replaced.
  utimesSync(target, new Date(2026, 11, 16, 9, 5), new Date(2026, 11, 16, 9, 5));
  const fresh2 = candidateName(target);
  writeFileSync(fresh2, 'newer');
  assert.equal(promote(fresh2, target), join(d, 'reel-2026-12-16-0905-2.mp4'));
  assert.equal(readFileSync(kept, 'utf8'), 'old');
  assert.equal(readFileSync(join(d, 'reel-2026-12-16-0905-2.mp4'), 'utf8'), 'new');
  // An empty new file never replaces the last good one.
  const empty = candidateName(target);
  writeFileSync(empty, '');
  assert.throws(() => promote(empty, target));
  assert.equal(readFileSync(target, 'utf8'), 'newer');
  rmSync(d, {recursive: true});
});

test('every run gets its own candidate name', () => {
  const names = new Set(Array.from({length: 50}, () => candidateName('/x/out/reel.mp4')));
  assert.equal(names.size, 50);
});

test('a failed replacement leaves the current file in place and adds nothing', () => {
  const d = scratch();
  const target = join(d, 'reel.mp4');
  writeFileSync(target, 'good');
  // A candidate the rename cannot move over a file: a folder holding a file.
  const bad = join(d, 'bad.mp4');
  mkdirSync(bad);
  writeFileSync(join(bad, 'x'), 'x');
  assert.throws(() => promote(bad, target));
  assert.equal(readFileSync(target, 'utf8'), 'good');
  assert.deepEqual(readdirSync(d).sort(), ['bad.mp4', 'reel.mp4']);
  rmSync(d, {recursive: true});
});

test('a rename refused on Windows (file open in a player) says where the new file is', () => {
  const d = scratch();
  const target = join(d, 'reel.mp4');
  writeFileSync(target, 'good');
  const fresh = candidateName(target);
  writeFileSync(fresh, 'new');
  const busy = () => { throw Object.assign(new Error('EBUSY: resource busy or locked'), {code: 'EBUSY'}); };
  assert.throws(() => promote(fresh, target, busy), (e) => e.fresh === fresh && e.message.includes(fresh) && /open in a video player/.test(e.message));
  assert.equal(readFileSync(target, 'utf8'), 'good');
  assert.equal(readFileSync(fresh, 'utf8'), 'new');
  assert.deepEqual(readdirSync(d).sort(), [fresh.slice(d.length + 1), 'reel.mp4'].sort());
  rmSync(d, {recursive: true});
});

test('a lock is taken over only when its owner process is gone, never by age', () => {
  const d = scratch();
  const lock = join(d, '.promote.lock');
  // A process that has ended: its id is free.
  const dead = spawnSync(process.execPath, ['-e', 'process.stdout.write(String(process.pid))'], {encoding: 'utf8'}).stdout.trim();
  assert.ok(!processAlive(Number(dead)));
  writeFileSync(lock, dead); // made just now, but its owner is gone
  assert.equal(withLock(d, () => 'took over'), 'took over');
  assert.ok(!existsSync(lock));
  // A running owner (this test process) with a lock two hours old: never taken.
  writeFileSync(lock, String(process.pid));
  const old = new Date(Date.now() - 2 * 3600 * 1000);
  utimesSync(lock, old, old);
  assert.throws(() => withLock(d, () => 'stolen', 300), /Another render/);
  assert.equal(readFileSync(lock, 'utf8'), String(process.pid));
  rmSync(d, {recursive: true});
});

test('only one run promotes at a time', () => {
  const d = scratch();
  withLock(d, () => {
    assert.ok(existsSync(join(d, '.promote.lock')));
    assert.throws(() => withLock(d, () => 'second', 300), /Another render/);
  });
  assert.ok(!existsSync(join(d, '.promote.lock')));
  assert.equal(withLock(d, () => 'after'), 'after');
  rmSync(d, {recursive: true});
});

test('the test clip maker refuses raw and any folder that is not empty', () => {
  const r1 = runPy('scripts/make_test_clips.py', resolve('raw'));
  assert.notEqual(r1.status, 0);
  assert.match(r1.stderr, /owner's own clips/);
  const d = scratch();
  writeFileSync(join(d, 'notes.txt'), 'owner notes');
  const r2 = runPy('scripts/make_test_clips.py', d);
  assert.notEqual(r2.status, 0);
  assert.match(r2.stderr, /not an empty folder/);
  assert.deepEqual(readdirSync(d), ['notes.txt']);
  assert.equal(readFileSync(join(d, 'notes.txt'), 'utf8'), 'owner notes');
  const before = readdirSync('scripts').sort();
  const r3 = runPy('scripts/make_test_clips.py', 'scripts');
  assert.notEqual(r3.status, 0);
  assert.deepEqual(readdirSync('scripts').sort(), before);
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
  assert.ok(!existsSync(join(d, 'clips')));
  rmSync(d, {recursive: true});
});

test('the file check decodes everything: a cut-off reel or cover fails', () => {
  const d = scratch();
  const whole = readFileSync('preview/sample-reel.mp4');
  writeFileSync(join(d, 'cut.mp4'), whole.subarray(0, Math.floor(whole.length / 2)));
  assert.equal(decodeAll('preview/sample-reel.mp4').ok, true);
  assert.equal(decodeAll(join(d, 'cut.mp4')).ok, false);
  const r = spawnSync(process.execPath, ['scripts/verify-render.mjs', join(d, 'cut.mp4')], {encoding: 'utf8'});
  assert.match(r.stdout, /FAIL {2}Decodes to the end/);
  const jpg = readFileSync('preview/sample-cover.jpg');
  writeFileSync(join(d, 'cut.jpg'), jpg.subarray(0, Math.floor(jpg.length / 3)));
  assert.equal(decodeAll('preview/sample-cover.jpg').ok, true);
  assert.equal(decodeAll(join(d, 'cut.jpg')).ok, false);
  rmSync(d, {recursive: true});
});

test('no browser installed means no browser path (render then stops instead of downloading)', () => {
  const d = scratch();
  assert.equal(findBrowser(d), null);
  rmSync(d, {recursive: true});
});
