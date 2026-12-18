// Checks edit.json, then renders it to a new dated file in out/. Never writes over a render.
//   node scripts/render.mjs edit.json
// Uses only a render browser already installed (here, or in the class 2 reel folder ../reel);
// it never downloads one mid-job.
import {spawnSync} from 'node:child_process';
import {existsSync, mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {findBrowser} from './browser.mjs';
import {concurrencyArgs} from './concurrency.mjs';

// Concurrency: nothing is passed unless GT_RENDER_CONCURRENCY is set, so remotion.config.ts decides (memory based).
const concurrency = concurrencyArgs(process.env);
if (concurrency === null) {
  console.error(`GT_RENDER_CONCURRENCY must be a whole number from 1 to 8; it is "${process.env.GT_RENDER_CONCURRENCY}".`);
  process.exit(1);
}

const file = process.argv[2] ?? 'edit.json';
const check = spawnSync(process.execPath, ['scripts/check-edit.mjs', file], {stdio: 'inherit'});
if (check.status !== 0) process.exit(check.status ?? 1);
mkdirSync('out', {recursive: true});
const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
const out = join('out', `reel-${stamp}.mp4`);
if (existsSync(out)) {
  console.error(`${out} already exists; wait a second and run again.`);
  process.exit(1);
}
// Look here first, then in the class 2 reel folder next to this one.
const browser = findBrowser('.') ?? findBrowser('../reel');
if (!browser) {
  console.error('No render browser in node_modules/.remotion here or in ../reel, and this render never downloads one.');
  console.error('Install it once, after you said yes (about 100 to 150 MB):  npx remotion browser ensure');
  process.exit(1);
}
const npx = process.platform === 'win32' ? 'npx.cmd' : 'npx';
const args = ['remotion', 'render', 'src/index.ts', 'RawToReel', out, `--props=${file}`, '--codec=h264', '--crf=18',
  '--audio-codec=aac', '--audio-bitrate=192k', '--pixel-format=yuv420p', `--browser-executable=${browser}`, ...concurrency];
const r = spawnSync(npx, args, {stdio: 'inherit', shell: process.platform === 'win32'});
if (r.error) console.error(`Could not start the render: ${r.error.message}`);
if (r.status !== 0) {
  console.error('The render failed. If it says the browser is missing, run the class 2 reel setup first (README, Set up once).');
  process.exit(r.status ?? 1);
}
console.log(`\nRendered ${out}. Now check the file itself (README, "Check the render itself"): words, cutcheck, sheets.`);
