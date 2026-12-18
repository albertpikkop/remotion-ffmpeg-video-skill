// The render, made safe for the owner's last good reel.
//   node scripts/render.mjs            (npm run render)  check, render, verify, then keep
//   node scripts/render.mjs --cover    (npm run cover)   the cover JPG, the same way
//   node scripts/render.mjs --dir=smoke-test/x           another folder holding reel.json, public/, out/
// 1. Runs the check on reel.json (for the cover too) and stops if any rule fails.
// 2. Renders to a name of this run's own, out/reel.new-<date>-<id>.mp4 (cover.new-...jpg),
//    with the browser installed by `npm run setup`; it never downloads one.
// 3. Verifies the new file, decoding all of it. A file that fails keeps its .new- name and the
//    last good one is untouched.
// 4. Only then, one run at a time: the old out/reel.mp4 is kept as out/reel-<date>-<time>.mp4
//    and the new one replaces it in a single rename. Nothing is deleted or written over.
import {spawnSync} from 'node:child_process';
import {existsSync, mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname, join, resolve} from 'node:path';
import {installedBrowser} from './browser.mjs';
import {decodeAll} from './decode.mjs';
import {concurrencyArgs} from './concurrency.mjs';
import {candidateName, promote} from './keep.mjs';

const args = process.argv.slice(2);
const cover = args.includes('--cover');
const dir = resolve((args.find((a) => a.startsWith('--dir=')) || '--dir=.').slice(6));
const props = join(dir, 'reel.json');
const outDir = join(dir, 'out');
const browser = installedBrowser();
// The CLI's own entry file, run with this Node: no npx, so nothing can prompt or install mid-job.
const cli = join(dirname(createRequire(import.meta.url).resolve('@remotion/cli/package.json')), 'remotion-cli.js');
const node = (file, ...rest) => spawnSync(process.execPath, [file, ...rest], {stdio: 'inherit'}).status === 0;

// Concurrency: nothing is passed unless GT_RENDER_CONCURRENCY is set, so remotion.config.ts decides (memory based).
const concurrency = cover ? [] : concurrencyArgs(process.env);
if (concurrency === null) {
  console.error(`GT_RENDER_CONCURRENCY must be a whole number from 1 to 8; it is "${process.env.GT_RENDER_CONCURRENCY}".`);
  process.exit(1);
}

if (!existsSync(props)) {
  console.error(`No reel.json in ${dir}.`);
  process.exit(1);
}
if (!node(resolve('scripts/check-reel.mjs'), props)) {
  console.error('\nNot rendered: fix the FAIL lines above first.');
  process.exit(1);
}
mkdirSync(outDir, {recursive: true});
const target = join(outDir, cover ? 'cover.jpg' : 'reel.mp4');
const fresh = candidateName(target);

const common = [`--props=${props}`, `--public-dir=${join(dir, 'public')}`, `--browser-executable=${browser}`];
const job = cover
  ? ['still', 'Cover', fresh, ...common, '--image-format=jpeg', '--jpeg-quality=90']
  : ['render', 'Reel', fresh, ...common, ...concurrency, '--x264-preset=medium', '--crf=21', '--max-rate=4M',
     '--buffer-size=8M', '--audio-bitrate=128k', '--color-space=bt709'];
const t0 = Date.now();
if (!node(cli, ...job)) {
  console.error(`\nThe ${cover ? 'cover' : 'render'} stopped with an error. ${existsSync(target) ? `${target} is unchanged.` : ''}`);
  process.exit(1);
}
const took = ((Date.now() - t0) / 1000).toFixed(0);

let ok;
if (cover) {
  const r = spawnSync('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=codec_name,width,height', '-of', 'csv=p=0', fresh], {encoding: 'utf8'});
  const dec = decodeAll(fresh);
  ok = r.status === 0 && r.stdout.trim() === 'mjpeg,1080,1920' && dec.ok && dec.frames === 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  Cover is a 1080 by 1920 JPG that decodes  (${r.stdout.trim() || r.stderr.trim()}${dec.errors ? `; ${dec.errors}` : ''})`);
} else {
  ok = node(resolve('scripts/verify-render.mjs'), fresh);
}
if (!ok) {
  console.error(`\nThe new file failed its check and was not kept as ${target}. It is at ${fresh}. ${existsSync(target) ? `The last good one, ${target}, is unchanged.` : ''}`);
  process.exit(1);
}
let kept;
try {
  kept = promote(fresh, target);
} catch (e) {
  console.error(`\n${e.message}`);
  process.exit(1);
}
console.log(`\nDone in ${took} s: ${target}${kept ? `. The one before is kept as ${kept}` : ''}.`);
