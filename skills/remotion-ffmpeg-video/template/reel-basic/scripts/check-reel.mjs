// Checks reel.json against the five rules of the class-2 reel before any render.
//   node scripts/check-reel.mjs reel.json
// Exit 0 when every rule passes. Reads public/clips/clips.json (from prep_clips.py) and
// public/captions/index.json (from transcribe.mjs) when they are there.
import {existsSync, readFileSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {
  FPS, HOOK_SECONDS, MAX_GAP_SECONDS, MAX_SECONDS, breaksMidPhrase, buildTimeline, captionPages, changeMoments,
  TEXT_BOXES, heardInShot, heardShare, layoutBlock, overlaps, parseLine, plainText, textLayers, wordTimings,
} from '../src/timeline.mjs';

const file = resolve(process.argv[2] || 'reel.json');
const root = dirname(file);
const reel = JSON.parse(readFileSync(file, 'utf8'));
const readJson = (p) => (existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : null);
const clips = readJson(join(root, 'public/clips/clips.json'));

const results = [];
const check = (ok, rule, detail) => results.push({ok, rule, detail});
const notes = [];

const shots = reel.shots || [];
const {totalFrames, ctaStart} = buildTimeline(reel);
const total = totalFrames / FPS;
check(shots.length >= 3, 'At least 3 shots', `${shots.length} shots`);
check(total >= 6 && total <= MAX_SECONDS, `Length 6 to ${MAX_SECONDS} s`, `${total.toFixed(2)} s`);

// 1. Hook by 1.5 s: the opening line is on screen from frame 0 (the template does that);
// it must be short, and the speaking must start right away.
const hook = shots[0] || {};
const hookWords = parseLine(hook.line).length;
check(hookWords >= 2 && hookWords <= 6, 'Hook line is 2 to 6 words', `"${plainText(hook.line)}" is ${hookWords} words`);
const transcripts = readJson(join(root, 'public/captions/index.json')) || {};
const hookCaps = transcripts[hook.clip];
const {shots: timed} = buildTimeline(reel);
if (hookCaps && hookCaps.length) {
  const end = hookCaps[hookCaps.length - 1].endMs / 1000 - (hook.from || 0);
  const lineEnd = Math.min(end, ...wordTimings(hook, hookCaps).slice(-1).map((w) => w.end));
  check(lineEnd <= HOOK_SECONDS + 0.05, `Hook spoken by ${HOOK_SECONDS} s`, `ends at ${lineEnd.toFixed(2)} s`);
} else if (clips && clips[hook.clip]) {
  const s = clips[hook.clip].speech_starts_at - (hook.from || 0);
  check(s <= 0.4, 'Speaking starts by 0.4 s in shot 1', `starts at ${s.toFixed(2)} s; set "from" to ${Math.max(0, clips[hook.clip].speech_starts_at - 0.15).toFixed(2)}`);
}

// 2. Captions: every shot has its words, and 1 or 2 key words per shot (the hook may have 1).
shots.forEach((s, i) => {
  const words = parseLine(s.line);
  const keys = words.filter((w) => w.key).length;
  check(words.length > 0, `Shot ${i + 1} has its spoken line`, `${words.length} words`);
  check(keys >= 1 && keys <= 2, `Shot ${i + 1} has 1 or 2 key words in *stars*`, `${keys} marked`);
  const perSecond = words.length / s.seconds;
  check(perSecond <= 4, `Shot ${i + 1} captions readable (at most 4 words a second)`, `${perSecond.toFixed(1)} a second`);
  // A rough comparison only (a fuzzy match of at least half the words), to catch an English
  // translation or a line from another shot. It proves nothing about spelling: the owner reads
  // every line before the render.
  const heard = heardInShot(s, transcripts[s.clip], 0.3);
  if (heard.length) {
    const share = heardShare(s.line, heard);
    const ok = share >= 0.5 || s.said === true;
    check(ok, `Shot ${i + 1} line roughly matches the speech`, share >= 0.5
      ? `about ${Math.round(share * 100)}% of its words heard; the owner still reads it`
      : s.said === true ? `${Math.round(share * 100)}% heard; the owner confirmed it ("said": true)`
      : `only ${Math.round(share * 100)}% of its words were heard. Heard: "${heard.join(' ')}". Write the words as said, in Roman letters, not a translation. If the owner confirms the line is right, add "said": true to this shot`);
  } else if (words.length) {
    notes.push(`Shot ${i + 1}: no speech heard in this part of ${s.clip}, so its line was not compared. The owner must read it.`);
  }
  if (i > 0 && words.length) {
    const t = timed[i];
    const pages = captionPages(wordTimings(t, transcripts[s.clip]), t.frames / FPS);
    const bad = pages.filter((p, k) => breaksMidPhrase(p, k === 0, pages[k + 1]?.words[0], words.length === 1)).map((p) => `"${p.words.map((w) => w.text).join(' ')}"`);
    check(!bad.length, `Shot ${i + 1} captions break at phrase ends`,
      bad.length ? `${bad.join(', ')} ends mid-phrase; reword the line or add a comma` : pages.map((p) => p.words.map((w) => w.text).join(' ')).join(' | '));
  }
});

// 3. One or two fact cards, short enough to read on a phone.
const facts = shots.flatMap((s) => s.facts || []);
check(facts.length >= 1 && facts.length <= 2, '1 or 2 fact cards', `${facts.length}`);
facts.forEach((f) => check(f.length <= 24, `Fact card short: "${f}"`, `${f.length} of 24 characters`));
shots.forEach((s, i) => check((s.facts || []).length <= 2 && (!(s.facts || []).length || s.seconds >= 2.5),
  `Shot ${i + 1} fact cards fit`, `${(s.facts || []).length} cards in ${s.seconds} s`));

// 4. Something changes at least every 3 s.
const m = [...changeMoments(reel), total];
let gap = 0, at = 0;
for (let i = 1; i < m.length; i++) if (m[i] - m[i - 1] > gap) { gap = m[i] - m[i - 1]; at = m[i - 1]; }
check(gap <= MAX_GAP_SECONDS, `A change at least every ${MAX_GAP_SECONDS} s`, `longest still stretch ${gap.toFixed(2)} s from ${at.toFixed(2)} s`);

// No line of any text block holds a lone short token ("5,", "hai."), and every block fits.
{
  const blocks = [['Hook', hook.line, TEXT_BOXES.hook]];
  shots.forEach((s, i) => {
    if (i > 0) {
      const t = timed[i];
      captionPages(wordTimings(t, transcripts[s.clip]), t.frames / FPS)
        .forEach((p, k) => blocks.push([`Shot ${i + 1} caption page ${k + 1}`, p.words.map((w) => w.text).join(' '), TEXT_BOXES.caption]));
    }
    (s.facts || []).forEach((f, k) => blocks.push([`Shot ${i + 1} fact card ${k + 1}`, f, TEXT_BOXES.fact]));
  });
  blocks.push(['End card', reel.cta?.text || '', TEXT_BOXES.cta]);
  if (reel.cta?.sub) blocks.push(['End card line under it', reel.cta.sub, {...TEXT_BOXES.sub, lines: 2}]);
  blocks.push(['Cover', reel.cover?.text || '', TEXT_BOXES.cover]);
  const bad = [];
  for (const [name, text, box] of blocks) {
    const l = layoutBlock(text, box);
    if (l.lone.length) bad.push(`${name}: "${l.lone.join('", "')}" alone on a line (${l.lines.join(' / ')})`);
    else if (!l.fits) bad.push(l.widest > box.width
      ? `${name}: a line is ${l.widest}px wide even at ${l.px}px, wider than its ${box.width}px; shorten the longest word or split it`
      : `${name}: does not fit in ${box.lines} line(s) even at ${l.px}px; shorten it`);
  }
  check(!bad.length, 'No lone short word on a line; every text block fits', bad.length ? bad.slice(0, 3).join('; ') : `${blocks.length} blocks`);
}

// No two text layers on screen at the same time in the same place (the end card hides all).
const clash = overlaps(textLayers(reel, transcripts));
check(!clash.length, 'No text layers overlap', clash.length
  ? clash.slice(0, 3).map(([a, b]) => `${a.name} and ${b.name} at ${Math.max(a.from, b.from).toFixed(2)} s`).join('; ')
  : 'hook, captions, fact cards and end card each have their own time or place');
check(!reel.guide, 'Test labels off ("guide" is not true)', reel.guide ? 'turn "guide" off before the real render' : 'off');

// 5. It ends with what to do.
const ctaWords = parseLine(reel.cta?.text).length;
check(ctaWords >= 2 && ctaWords <= 7, 'Call to action, 2 to 7 words', `"${plainText(reel.cta?.text)}"`);
check(total - ctaStart / FPS >= 2.5, 'End card on screen 2.5 s or more', `${(total - ctaStart / FPS).toFixed(2)} s`);

// Cover, clips, house rules.
const coverWords = parseLine(reel.cover?.text).length;
check(coverWords >= 3 && coverWords <= 6, 'Cover has 3 to 6 words', `${coverWords} words`);
const allText = JSON.stringify(reel);
check(!/[\u2014\u2013]/.test(allText), 'No em or en dashes', /[\u2014\u2013]/.test(allText) ? 'found one' : 'none');
if (clips) {
  for (const s of [...shots, {clip: reel.cover?.clip, from: reel.cover?.at, seconds: 0.04}]) {
    const c = clips[s.clip];
    check(!!c, `Clip ${s.clip} prepared`, c ? `${c.seconds} s long` : 'not in public/clips; run the prep step');
    if (c) check((s.from || 0) + s.seconds <= c.seconds + 0.02, `Clip ${s.clip} is long enough`, `needs ${((s.from || 0) + s.seconds).toFixed(2)} s, has ${c.seconds} s`);
  }
} else {
  check(false, 'Clips prepared', 'no public/clips/clips.json; run the prep step first');
}

const bad = results.filter((r) => !r.ok);
for (const r of results) console.log(`${r.ok ? 'PASS' : 'FAIL'}  ${r.rule}  (${r.detail})`);
for (const n of notes) console.log(`NOTE  ${n}`);
console.log(bad.length ? `\n${bad.length} rule(s) failed. Fix reel.json, then run the check again.` : `\nAll ${results.length} checks pass. Length ${total.toFixed(2)} s.`);
process.exit(bad.length ? 1 : 0);
