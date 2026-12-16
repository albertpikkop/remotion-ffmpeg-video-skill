// On-laptop speech-to-text for the captions. Nothing is uploaded.
//   node scripts/transcribe.mjs            (every clip in public/clips, English and Hinglish)
//   node scripts/transcribe.mjs --hi       (Hindi: words come out in Devanagari)
//   node scripts/transcribe.mjs 3a.mp4     (only the clips named; the others are kept)
// First run downloads whisper.cpp and the "base" model (about 150 MB) into ./whisper.
// Writes public/captions/index.json with each word's time per clip, then prints each clip's words
// so the owner can correct them into the "line" of that shot in reel.json. The corrected
// line is what shows on screen; the file only gives the timing.
import {execFileSync} from 'node:child_process';
import {existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {downloadWhisperModel, installWhisperCpp, toCaptions, transcribe} from '@remotion/install-whisper-cpp';

// 1.5.5: builds with plain make on a Mac (no cmake), and Remotion hosts a ready Windows build.
const VERSION = '1.5.5';
const MODEL = 'base';
const language = process.argv.includes('--hi') ? 'hi' : 'en';
const whisperPath = resolve('whisper');
const clipsDir = resolve('public/clips');
const outDir = resolve('public/captions');

await installWhisperCpp({to: whisperPath, version: VERSION, printOutput: true});
await downloadWhisperModel({model: MODEL, folder: whisperPath, printOutput: true});
mkdirSync(outDir, {recursive: true});

const named = process.argv.slice(2).filter((a) => !a.startsWith('--'));
const clips = readdirSync(clipsDir).filter((f) => f.endsWith('.mp4') && (!named.length || named.includes(f))).sort();
const indexFile = join(outDir, 'index.json');
const all = existsSync(indexFile) ? JSON.parse(readFileSync(indexFile, 'utf8')) : {};
if (!clips.length) {
  console.error('No clips in public/clips. Run the prep step first.');
  process.exit(1);
}
for (const clip of clips) {
  const wav = join(outDir, `${clip}.16k.wav`);
  // whisper.cpp reads 16 kHz mono WAV only.
  execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-i', join(clipsDir, clip), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', wav]);
  const t0 = Date.now();
  const {transcription} = await transcribe({
    inputPath: wav, whisperPath, whisperCppVersion: VERSION, model: MODEL,
    tokenLevelTimestamps: true, splitOnWord: true, language, printOutput: false,
  });
  rmSync(wav);
  const {captions} = toCaptions({whisperCppOutput: {transcription}});
  // Whisper writes noise as tags, "[BLANK_AUDIO]" or "(upbeat music)": those are not words.
  const words = [];
  let inTag = false;
  for (const c of captions) {
    const text = c.text.trim();
    if (!text) continue;
    const opens = /^[[(]/.test(text);
    const closes = /[\])]$/.test(text);
    if (inTag || opens) {
      inTag = !closes;
      continue;
    }
    words.push({text, startMs: c.startMs, endMs: c.endMs});
  }
  all[clip] = words;
  console.log(`${clip} (${((Date.now() - t0) / 1000).toFixed(1)} s): ${words.map((w) => w.text).join(' ') || '[no speech heard]'}`);
}
writeFileSync(indexFile, JSON.stringify(all, null, 1) + '\n');
console.log(`\nWord timings are in ${indexFile}. Now correct each line in reel.json; mark 1 or 2 key words with *stars*.`);
if (!existsSync('reel.json')) console.log('There is no reel.json here yet: copy reel.json from the template first.');
