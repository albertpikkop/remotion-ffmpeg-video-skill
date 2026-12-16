// The render test for a new laptop, with no footage: `npm run smoke`.
// Everything happens in a new folder, smoke-test/<date>-<time>, with its own raw, public and
// out folders. The owner's raw, public/clips, reel.json and out are never read or written.
// Steps: make 6 stand-in clips, prepare them, run the check, render the reel and verify it,
// make the cover. Prints the minutes for each step. Never post the test reel.
import {spawnSync} from 'node:child_process';
import {copyFileSync, existsSync, mkdirSync, writeFileSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {installedBrowser} from './browser.mjs';
import {stamp} from './keep.mjs';

installedBrowser(); // stop now, not after the clips, if setup was skipped
let dir = resolve('smoke-test', stamp());
for (let n = 2; existsSync(dir); n++) dir = resolve('smoke-test', `${stamp()}-${n}`);
for (const d of ['raw', 'public/clips', 'public/captions', 'public/fonts', 'out']) mkdirSync(join(dir, d), {recursive: true});
copyFileSync('public/fonts/Inter-ExtraBold.ttf', join(dir, 'public/fonts/Inter-ExtraBold.ttf'));
copyFileSync('scripts/smoke-reel.json', join(dir, 'reel.json'));
writeFileSync(join(dir, 'public/captions/index.json'), '{}\n'); // the stand-in clips carry no words

const py = process.platform === 'win32' ? ['py', '-3'] : ['python3'];
const times = [];
function step(name, cmd, args) {
  console.log(`\n== ${name}`);
  const t0 = Date.now();
  const r = spawnSync(cmd, args, {stdio: 'inherit'});
  const secs = (Date.now() - t0) / 1000;
  times.push([name, secs]);
  if (r.status !== 0) {
    console.error(`\nSmoke test stopped at "${name}" (${r.error ? r.error.message : `exit ${r.status}`}). Files are in ${dir}.`);
    process.exit(1);
  }
}
step('Make 6 stand-in clips', py[0], [...py.slice(1), 'scripts/make_test_clips.py', join(dir, 'raw')]);
step('Prepare the clips', py[0], [...py.slice(1), 'scripts/prep_clips.py', join(dir, 'raw'), join(dir, 'public/clips')]);
step('Check, render and verify the reel', process.execPath, ['scripts/render.mjs', `--dir=${dir}`]);
step('Cover', process.execPath, ['scripts/render.mjs', '--cover', `--dir=${dir}`]);

console.log('\nSmoke test passed. Write down the render time:');
for (const [name, secs] of times) console.log(`  ${name}: ${Math.floor(secs / 60)} min ${Math.round(secs % 60)} s`);
console.log(`Test files: ${dir} (stand-in clips only: never post them; delete the smoke-test folder when you like).`);
