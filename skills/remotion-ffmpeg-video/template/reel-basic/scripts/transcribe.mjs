// On-laptop speech-to-text for caption timing. Nothing is uploaded.
//   node scripts/transcribe.mjs             Hinglish (the default): Hindi and English words, in Roman letters
//   node scripts/transcribe.mjs --english   plain English speech
//   node scripts/transcribe.mjs 3a.mp4      only the clips named; the others are kept
//   node scripts/transcribe.mjs --install-only   (npm run setup does this) only installs whisper.cpp and the model
// The install downloads whisper.cpp and the "small" model (about 490 MB) into ./whisper.
// The 16 kHz sound copy whisper reads goes to the system's temp folder and is always removed,
// so no recording is ever left inside the project.
// Writes public/captions/index.json with each word's time per clip and prints what it heard.
// Next step: `node scripts/heard-lines.mjs` puts what was heard next to each shot's line in
// reel.json, for the owner's AI to correct. The corrected line is what shows on screen; the
// file only gives the timing.
//
// Why these settings (tested 16 Dec 2026 on 3 Hinglish clips, 114 words): asking whisper for
// English with a Roman Hinglish example sentence as the prompt keeps the Hindi words and writes
// them in Roman letters. Without the prompt it translates them into English; asking for Hindi
// gives Devanagari or Urdu script, which the template's font cannot draw. Model "small" got
// about 4 words in 5 exactly right; "base" about half.
import {execFileSync} from 'node:child_process';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {downloadWhisperModel, installWhisperCpp, toCaptions, transcribe} from '@remotion/install-whisper-cpp';

// 1.5.5: builds with plain make on a Mac (no cmake), and Remotion hosts a ready Windows build.
const VERSION = '1.5.5';
const MODEL = 'small';
const ENGLISH = process.argv.includes('--english');
// An example of how the owner speaks, in the spelling we want back.
const HINGLISH_PROMPT = 'Haan toh dekhiye, aaj main aapko apne kaam ke baare mein batata hoon. Yeh bahut accha hai.';
if (process.argv.includes('--hi')) {
  console.error('--hi is gone: it gave Devanagari or Urdu script. The default now writes Hindi in Roman letters.');
  process.exit(1);
}
const whisperPath = resolve('whisper');
const clipsDir = resolve('public/clips');
const outDir = resolve('public/captions');
const INSTALL_ONLY = process.argv.includes('--install-only');

const named = process.argv.slice(2).filter((a) => !a.startsWith('--'));
const clips = INSTALL_ONLY || !existsSync(clipsDir) ? []
  : readdirSync(clipsDir).filter((f) => f.endsWith('.mp4') && (!named.length || named.includes(f))).sort();
if (!INSTALL_ONLY && !clips.length) {
  console.error('No prepared clips in public/clips yet. Put the phone clips in raw, run the prep step, then this again.');
  console.error('To install speech-to-text without clips (before class): npm run setup');
  process.exit(1);
}

await installWhisperCpp({to: whisperPath, version: VERSION, printOutput: true});
await downloadWhisperModel({model: MODEL, folder: whisperPath, printOutput: true});
if (INSTALL_ONLY) {
  console.log('Speech-to-text is installed.');
  process.exit(0);
}
mkdirSync(outDir, {recursive: true});
const indexFile = join(outDir, 'index.json');
const all = existsSync(indexFile) ? JSON.parse(readFileSync(indexFile, 'utf8')) : {};
for (const clip of clips) {
  const tmp = mkdtempSync(join(tmpdir(), 'reel-wav-'));
  const wav = join(tmp, 'clip.16k.wav');
  let transcription;
  const t0 = Date.now();
  try {
    // whisper.cpp reads 16 kHz mono WAV only.
    execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-i', join(clipsDir, clip), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', wav]);
    ({transcription} = await transcribe({
      inputPath: wav, whisperPath, whisperCppVersion: VERSION, model: MODEL,
      tokenLevelTimestamps: true, splitOnWord: true, language: 'en', printOutput: false,
      additionalArgs: ENGLISH ? [] : ['--prompt', HINGLISH_PROMPT],
    }));
  } finally {
    rmSync(tmp, {recursive: true, force: true});
  }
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
console.log(`\nMode: ${ENGLISH ? 'English' : 'Hinglish (Roman letters)'}. Word timings are in ${indexFile}.`);
console.log('Next: node scripts/heard-lines.mjs, then correct each line in reel.json.');
if (!existsSync('reel.json')) console.log('There is no reel.json here yet: copy reel.json from the template first.');
