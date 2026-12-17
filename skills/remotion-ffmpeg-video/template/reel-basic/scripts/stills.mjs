// Review frames before the full render: the first frame, the 1.5 s mark, the middle of every
// shot, each fact card, the call to action and the last frame. One bundle, many stills.
//   node scripts/stills.mjs          writes out/stills/<date>-<time>/*.jpg, a new folder each run,
//                                    so earlier review frames are never written over
import {existsSync, mkdirSync, readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {bundle} from '@remotion/bundler';
import {renderStill, selectComposition} from '@remotion/renderer';
import {FPS, buildTimeline, factAt} from '../src/timeline.mjs';
import {installedBrowser} from './browser.mjs';
import {stamp} from './keep.mjs';

// The browser from `npm run setup`; never a download in the middle of a job.
const browserExecutable = installedBrowser();
const reel = JSON.parse(readFileSync('reel.json', 'utf8'));
const {shots, totalFrames, ctaStart} = buildTimeline(reel);
const frames = new Map([[0, 'first'], [Math.round(1.5 * FPS), 'hook-1.5s'], [ctaStart + 20, 'cta'], [totalFrames - 1, 'last']]);
for (const s of shots) {
  frames.set(s.startFrame + Math.floor(s.frames / 2), `shot${s.index + 1}-middle`);
  (s.facts || []).forEach((_, i) => frames.set(s.startFrame + Math.round((factAt(i) + 0.6) * FPS), `shot${s.index + 1}-fact${i + 1}`));
}
let folder = `out/stills/${stamp()}`;
for (let n = 2; existsSync(folder); n++) folder = `out/stills/${stamp()}-${n}`;
mkdirSync(folder, {recursive: true});
const serveUrl = await bundle({entryPoint: resolve('src/index.ts')});
const composition = await selectComposition({serveUrl, id: 'Reel', inputProps: reel, browserExecutable});
for (const [f, name] of [...frames].sort((a, b) => a[0] - b[0])) {
  const output = resolve(`${folder}/${String(f).padStart(4, '0')}-${name}.jpg`);
  await renderStill({serveUrl, composition, frame: f, output, inputProps: reel, imageFormat: 'jpeg', jpegQuality: 85, overwrite: false, browserExecutable});
  console.log(output);
}
