// Step between speech-to-text and the render: puts what was heard in each shot next to that
// shot's line in reel.json, as "heard". The owner's AI then corrects each "line":
//   - the words exactly as the owner said them, in Roman letters (Hinglish stays Hinglish,
//     never translated into English);
//   - names, prices and places fixed;
//   - 1 or 2 key words in *stars*.
// "heard" is only a reference; the video shows "line". An empty line is filled with what was
// heard, as a first draft. `npm run check` then fails any line that does not match the speech.
//   node scripts/heard-lines.mjs
import {existsSync, readFileSync, writeFileSync} from 'node:fs';
import {heardInShot, heardShare} from '../src/timeline.mjs';

const reel = JSON.parse(readFileSync('reel.json', 'utf8'));
const idx = 'public/captions/index.json';
const transcripts = existsSync(idx) ? JSON.parse(readFileSync(idx, 'utf8')) : {};
if (!Object.keys(transcripts).length) {
  console.error('No transcripts yet. Run node scripts/transcribe.mjs first.');
  process.exit(1);
}
reel.shots.forEach((s, i) => {
  const words = heardInShot(s, transcripts[s.clip]);
  s.heard = words.join(' ');
  if (!String(s.line || '').trim()) s.line = s.heard;
  const share = heardShare(s.line, heardInShot(s, transcripts[s.clip], 0.3));
  console.log(`Shot ${i + 1} (${s.clip}, from ${s.from || 0} s, ${s.seconds} s)`);
  console.log(`  heard: ${s.heard || '[nothing]'}`);
  console.log(`  line:  ${s.line}${share < 0.5 ? '   <- does not match what was said' : ''}`);
});

// One shot per line, so the owner can read the file.
const top = Object.entries(reel).filter(([k]) => k !== 'shots');
const out = ['{', ...top.map(([k, v]) => `  ${JSON.stringify(k)}: ${JSON.stringify(v)},`), '  "shots": [',
  reel.shots.map((s) => `    ${JSON.stringify(s)}`).join(',\n'), '  ]', '}'].join('\n');
writeFileSync('reel.json', out.replace(/,\n {2}"shots"/, ',\n  "shots"') + '\n');
console.log('\nWrote "heard" into reel.json. Now correct every "line" (Roman letters, as said), then npm run check.');
