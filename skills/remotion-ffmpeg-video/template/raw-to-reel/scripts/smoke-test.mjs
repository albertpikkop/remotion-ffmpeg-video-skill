// The render test for a new laptop, with no footage: `npm run smoke`.
// Makes stand-in clips (test patterns and a tone, no real footage), checks the example edit, renders it
// and checks the file. Everything happens in a new folder, smoke-test/<date>-<time>; your raw, public,
// edit.json and out are never read or written. Never post the test reel.
//   npm run smoke               make, check, render, verify
//   npm run smoke -- --no-render   make and check only (no browser needed)
// Needs ffmpeg and ffprobe, the render browser (here or in ../reel) and the Inter font (public/fonts here, or in
// ../reel or ../reel-basic). Prints the seconds each step took.
import {spawnSync} from 'node:child_process';
import {copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {createRequire} from 'node:module';
import {findBrowser} from './browser.mjs';
import {concurrencyArgs} from './concurrency.mjs';

const NO_RENDER = process.argv.includes('--no-render');
const FONT = 'fonts/Inter-ExtraBold.ttf';
const font = ['public', '../reel/public', '../reel-basic/public'].map((d) => join(d, FONT)).find(existsSync);
if (!font) {
  console.error(`Not found: public/${FONT}, ../reel/public/${FONT} or ../reel-basic/public/${FONT}. Copy it from the class 2 reel template.`);
  process.exit(1);
}
const concurrency = concurrencyArgs(process.env);
if (concurrency === null) {
  console.error(`GT_RENDER_CONCURRENCY must be a whole number from 1 to 8; it is "${process.env.GT_RENDER_CONCURRENCY}".`);
  process.exit(1);
}
const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
let dir = resolve('smoke-test', stamp);
for (let n = 2; existsSync(dir); n++) dir = resolve('smoke-test', `${stamp}-${n}`);
const pub = join(dir, 'public');
for (const d of ['public/clips', 'public/fonts', 'out']) mkdirSync(join(dir, d), {recursive: true});
copyFileSync(font, join(pub, FONT));
const edit = JSON.parse(readFileSync('edit.example.json', 'utf8'));
writeFileSync(join(dir, 'edit.json'), JSON.stringify(edit, null, 2) + '\n');

const times = [];
function step(name, cmd, args, opts = {}) {
  console.log(`\n== ${name}`);
  const t0 = Date.now();
  const r = spawnSync(cmd, args, {stdio: 'inherit', shell: process.platform === 'win32' && opts.shell, ...opts});
  const secs = (Date.now() - t0) / 1000;
  times.push([name, secs]);
  if (r.error || r.status !== 0) {
    console.error(`\nSmoke test stopped at: ${name}${r.error ? ` (${r.error.message})` : ''}. Folder: ${dir}`);
    process.exit(1);
  }
  return r;
}

// 1080x1920, 30 fps, long enough for every shot of the example (31.5 s); the spine and the raw copy carry a tone.
const seconds = Math.ceil(Math.max(...edit.shots.map((s) => s.to), ...edit.words.map((w) => w.end))) + 1;
const make = (file, pattern, tone, length = seconds) => step(`Make ${file}`, 'ffmpeg', ['-v', 'error', '-y',
  '-f', 'lavfi', '-i', `${pattern}=s=1080x1920:r=30`,
  ...(tone ? ['-f', 'lavfi', '-i', `sine=f=${tone}:sample_rate=48000`, '-c:a', 'aac', '-b:a', '128k', '-shortest'] : ['-an']),
  '-t', String(length), '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30', '-pix_fmt', 'yuv420p', join(pub, file)]);
make(edit.spine, 'testsrc2', 440);
make('clips/raw-sync.mp4', 'testsrc', 330);
// B-roll is only ever used for a few seconds at a time.
make('clips/broll-1.mp4', 'smptebars', null, 12);
make('clips/broll-2.mp4', 'rgbtestsrc', null, 12);
make('clips/broll-3.mp4', 'mandelbrot', null, 12);

step('Check the example edit', process.execPath, ['scripts/check-edit.mjs', join(dir, 'edit.json'), `--public=${pub}`]);
if (NO_RENDER) {
  console.log('\nMade and checked only (--no-render). Folder:', dir);
  process.exit(0);
}

const browser = findBrowser('.') ?? findBrowser('../reel');
if (!browser) {
  console.error('No render browser in node_modules/.remotion here or in ../reel. Run the class 2 reel setup first (npm run setup in ../reel).');
  process.exit(1);
}
const cli = join(dirname(createRequire(import.meta.url).resolve('@remotion/cli/package.json')), 'remotion-cli.js');
const out = join(dir, 'out', 'reel-smoke.mp4');
step('Render the example (about a minute on a laptop)', process.execPath, [cli, 'render', 'src/index.ts', 'RawToReel', out,
  `--props=${join(dir, 'edit.json')}`, `--public-dir=${pub}`, '--codec=h264', '--crf=18', '--audio-codec=aac', '--audio-bitrate=192k',
  '--pixel-format=yuv420p', `--browser-executable=${browser}`, ...concurrency]);

console.log('\n== Verify the file');
const probe = spawnSync('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=codec_name,width,height,r_frame_rate:format=duration',
  '-of', 'json', out], {encoding: 'utf8'});
const info = JSON.parse(probe.stdout || '{}');
const v = info.streams?.[0] ?? {};
const duration = Number(info.format?.duration);
const decode = spawnSync('ffmpeg', ['-v', 'error', '-i', out, '-f', 'null', '-'], {encoding: 'utf8'});
const want = Math.max(...edit.shots.map((s) => s.to));
const checks = [
  [`h264, 1080 by 1920, 30 fps (got ${v.codec_name} ${v.width}x${v.height} ${v.r_frame_rate})`, v.codec_name === 'h264' && v.width === 1080 && v.height === 1920 && v.r_frame_rate === '30/1'],
  [`length ${want} s plus or minus 0.5 (got ${duration?.toFixed?.(2)})`, Math.abs(duration - want) <= 0.5],
  ['decodes from first to last frame with no error', decode.status === 0 && decode.stderr.trim() === ''],
];
let failed = false;
for (const [text, ok] of checks) {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${text}`);
  if (!ok) failed = true;
}
console.log('\nTimes:');
for (const [name, secs] of times) console.log(`  ${secs.toFixed(0).padStart(4)} s  ${name}`);
if (failed) process.exit(1);
console.log(`\nSmoke test passed. ${out} is a test file: never post it.`);
