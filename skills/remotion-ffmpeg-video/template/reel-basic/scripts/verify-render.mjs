// Checks a rendered reel can be posted from a phone: under 15 MB, 1080 by 1920, 30 fps,
// H.264 and AAC, under 30 s, the index at the front of the file (faststart), so it
// starts playing before it has fully loaded, and the whole file decodes with every frame there.
//   node scripts/verify-render.mjs out/reel.mp4
import {execFileSync} from 'node:child_process';
import {closeSync, openSync, readSync, statSync} from 'node:fs';
import {decodeAll} from './decode.mjs';

const file = process.argv[2] || 'out/reel.mp4';
const MAX_MB = 15;
const info = JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', file], {encoding: 'utf8'}));
const v = info.streams.find((s) => s.codec_type === 'video');
const a = info.streams.find((s) => s.codec_type === 'audio');
const mb = statSync(file).size / 1e6;
const secs = Number(info.format.duration);

// Top-level MP4 boxes in order: faststart means "moov" comes before "mdat".
const order = [];
const fd = openSync(file, 'r');
const head = Buffer.alloc(16);
for (let pos = 0; order.length < 12; ) {
  if (readSync(fd, head, 0, 16, pos) < 8) break;
  let size = head.readUInt32BE(0);
  const type = head.toString('latin1', 4, 8);
  if (size === 1) size = Number(head.readBigUInt64BE(8));
  if (size < 8) break;
  order.push(type);
  pos += size;
}
closeSync(fd);

const dec = decodeAll(file);
const expected = Math.round(secs * 30);
const rows = [
  [mb <= MAX_MB, `Under ${MAX_MB} MB`, `${mb.toFixed(1)} MB`],
  [v && v.width === 1080 && v.height === 1920, '1080 by 1920', v ? `${v.width}x${v.height}` : 'no video'],
  [v && v.avg_frame_rate === '30/1', '30 fps', v?.avg_frame_rate],
  [v?.codec_name === 'h264', 'H.264 video', v?.codec_name],
  [a?.codec_name === 'aac', 'AAC sound', a ? `${a.codec_name}, ${Math.round(Number(a.bit_rate) / 1000)} kbit/s` : 'no sound'],
  [secs > 0 && secs < 30, 'Under 30 s', `${secs.toFixed(2)} s`],
  [order.indexOf('moov') >= 0 && order.indexOf('moov') < order.indexOf('mdat'), 'Faststart (index first)', order.join(' ')],
  [dec.ok && Math.abs(dec.frames - expected) <= 1, 'Decodes to the end, every frame there', `${dec.frames} of ${expected} frames${dec.errors ? `; ${dec.errors}` : ''}`],
];
for (const [ok, rule, detail] of rows) console.log(`${ok ? 'PASS' : 'FAIL'}  ${rule}  (${detail})`);
const bad = rows.filter((r) => !r[0]).length;
console.log(bad ? `\n${bad} check(s) failed.` : `\nReady to post: ${mb.toFixed(1)} MB, ${(info.format.bit_rate / 1e6).toFixed(1)} Mbit/s overall.`);
process.exit(bad ? 1 : 0);
