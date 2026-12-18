// Word times for a video, on this laptop, with the whisper.cpp the class 2 reel already installed.
// Nothing is uploaded and nothing is downloaded: if whisper.cpp or its model is missing, it stops.
//   node scripts/words.mjs public/spine.mp4 words.json          the spine, to fill edit.json "words"
//   node scripts/words.mjs out/reel-<date>.mp4 out/heard.json  the render, for tools/cutcheck.py
// Options: --whisper <folder> (default ../reel/whisper), --english for English-only speech.
// Writes [{"text", "start", "end"}] in seconds. These are what was heard: correct the text to the
// words as said before they go on screen. The times are what matters here.
import {execFileSync} from 'node:child_process';
import {existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {toCaptions, transcribe} from '@remotion/install-whisper-cpp';

const VERSION = '1.5.5';
const MODEL = 'small';
const HINGLISH_PROMPT = 'Haan toh dekhiye, aaj main aapko apne kaam ke baare mein batata hoon. Yeh bahut accha hai.';
const args = process.argv.slice(2);
const flag = (name) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
};
const ENGLISH = args.includes('--english');
const whisperPath = resolve(flag('--whisper') ?? '../reel/whisper');
const [input, output] = args.filter((a, i) => !a.startsWith('--') && args[i - 1] !== '--whisper');

if (!input || !output) {
  console.error('Usage: node scripts/words.mjs <video> <words.json> [--whisper <folder>] [--english]');
  process.exit(2);
}
if (!existsSync(input)) {
  console.error(`${input}: not found`);
  process.exit(1);
}
if (existsSync(output)) {
  console.error(`${output} already exists. Give a new name; nothing is written over.`);
  process.exit(1);
}
const hasModel = existsSync(whisperPath) && readdirSync(whisperPath).some((f) => f.includes(MODEL) && f.endsWith('.bin'));
if (!hasModel) {
  console.error(`No whisper.cpp with the "${MODEL}" model in ${whisperPath}.`);
  console.error('It is installed by the class 2 reel: in that folder run `npm run setup` (it asks first; about 490 MB).');
  console.error('Or point at another install: --whisper <folder>');
  process.exit(1);
}

const tmp = mkdtempSync(join(tmpdir(), 'raw-to-reel-'));
let transcription;
try {
  const wav = join(tmp, 'audio.16k.wav');
  // whisper.cpp reads 16 kHz mono WAV only. The WAV is in the temp folder and always removed.
  execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-i', input, '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', wav]);
  ({transcription} = await transcribe({
    inputPath: wav, whisperPath, whisperCppVersion: VERSION, model: MODEL,
    tokenLevelTimestamps: true, splitOnWord: true, language: 'en', printOutput: false,
    additionalArgs: ENGLISH ? [] : ['--prompt', HINGLISH_PROMPT],
  }));
} finally {
  rmSync(tmp, {recursive: true, force: true});
}
const {captions} = toCaptions({whisperCppOutput: {transcription}});
// Whisper writes noise as tags, "[BLANK_AUDIO]" or "(music)": those are not words.
const words = captions
  .map((c) => ({text: c.text.trim(), start: c.startMs / 1000, end: c.endMs / 1000}))
  .filter((w) => w.text && !/^[[(].*[\])]$/.test(w.text));
writeFileSync(output, JSON.stringify(words, null, 1) + '\n');
console.log(`${words.length} words to ${output}: ${words.map((w) => w.text).join(' ')}`);
