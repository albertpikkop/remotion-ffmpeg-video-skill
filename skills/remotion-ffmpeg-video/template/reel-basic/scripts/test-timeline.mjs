// Unit tests for the timing rules: node --test scripts/test-timeline.mjs
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {TEXT_BOXES, breaksMidPhrase, buildTimeline, captionPages, changeMoments, glueWords, heardShare, layoutBlock, overlaps, parseLine, punchTimes, sounds, textLayers, wordTimings} from '../src/timeline.mjs';

const reel = {
  shots: [
    {clip: '1.mp4', seconds: 3, line: 'Sofa covers in *Kharar*?'},
    {clip: '2.mp4', seconds: 4.3, line: 'We *stitch* to measure'},
    {clip: '3.mp4', seconds: 7.7, line: 'a b c d e f g', facts: ['Rs 1,200']},
  ],
  cta: {text: 'Message us on *WhatsApp*'},
};

test('key words in stars', () => {
  assert.deepEqual(parseLine('in *Kharar*?'), [{text: 'in', key: false}, {text: 'Kharar?', key: true}]);
});

test('shots touch, frames add up, rounding once', () => {
  const {shots, totalFrames} = buildTimeline(reel);
  for (let i = 1; i < shots.length; i++) assert.equal(shots[i].startFrame, shots[i - 1].startFrame + shots[i - 1].frames);
  assert.equal(totalFrames, 450 + 75); // shots, then the 2.5 s end card
});

test('a punch-in keeps every still stretch under 2.5 s, never on a cut', () => {
  for (const len of [2, 2.4, 3, 4.5, 6, 9.9]) {
    const pts = [0, ...punchTimes(len), len];
    for (let i = 1; i < pts.length; i++) assert.ok(pts[i] - pts[i - 1] <= 2.4 + 1e-9, `len ${len}`);
  }
  const m = [...changeMoments(reel), 15];
  for (let i = 1; i < m.length; i++) assert.ok(m[i] - m[i - 1] <= 3, `gap at ${m[i - 1]}`);
});

test('transcript timing is used when the word count matches', () => {
  const t = [{text: 'We', startMs: 1000, endMs: 1200}, {text: 'stitch', startMs: 1200, endMs: 1600},
    {text: 'to', startMs: 1600, endMs: 1700}, {text: 'measure', startMs: 1700, endMs: 2300}];
  const w = wordTimings({...reel.shots[1], from: 0.9}, t);
  assert.deepEqual(w.map((x) => +x.start.toFixed(2)), [0.1, 0.3, 0.7, 0.8]);
  assert.equal(w[1].key, true);
});

test('a word that started in the shot before is not counted', () => {
  const t = [{text: 'before', startMs: 0, endMs: 1050}, {text: 'We', startMs: 1050, endMs: 1200},
    {text: 'stitch', startMs: 1200, endMs: 1600}, {text: 'to', startMs: 1600, endMs: 1700}, {text: 'measure', startMs: 1700, endMs: 2300}];
  const w = wordTimings({...reel.shots[1], from: 1.0}, t);
  assert.equal(+w[0].start.toFixed(2), 0.05);
});

test('a corrected line with a different word count is spread over the spoken span', () => {
  const t = [{text: 'We', startMs: 500, endMs: 900}, {text: 'stitch', startMs: 900, endMs: 2500}];
  const w = wordTimings(reel.shots[1], t);
  assert.equal(w.length, 4);
  assert.equal(+w[0].start.toFixed(2), 0.5);
  assert.equal(+w[3].end.toFixed(2), 2.5);
});

test('caption pages hold at most 4 words and cover the shot', () => {
  const words = wordTimings(reel.shots[2], null);
  const pages = captionPages(words, 7.7);
  assert.ok(pages.every((p) => p.words.length <= 4));
  assert.equal(pages[0].start, 0);
  assert.equal(pages[pages.length - 1].end, 7.7);
});

test('captions break at phrase ends, not after "every" or "for a"', () => {
  const pages = (line) => captionPages(wordTimings({seconds: 4, line}, null), 4).map((p) => p.words.map((w) => w.text).join(' '));
  assert.deepEqual(pages('We *stitch* every cover to *measure*.'), ['We stitch', 'every cover', 'to measure.']);
  assert.deepEqual(pages('Message us on WhatsApp for a *free* sample.'), ['Message us', 'on WhatsApp', 'for a free sample.']);
  assert.deepEqual(pages('Fresh daily, delivered free.'), ['Fresh daily,', 'delivered free.']);
  assert.equal(breaksMidPhrase({words: [{text: 'WhatsApp'}, {text: 'for'}, {text: 'a'}]}), true);
  assert.equal(breaksMidPhrase({words: [{text: 'all'}, {text: 'my'}, {text: 'social'}]}), true);
});

test('nothing overlaps the end card; a fact card on the hook shot is caught', () => {
  assert.deepEqual(overlaps(textLayers(reel)), []);
  const bad = {...reel, shots: [{...reel.shots[0], facts: ['Rs 900', 'Open Sunday']}, ...reel.shots.slice(1)]};
  const clash = overlaps(textLayers(bad));
  assert.ok(clash.some(([a, b]) => a.name === 'hook' && b.name.includes('fact card 2')));
  const ends = textLayers(reel).filter((l) => l.name !== 'end card').every((l) => l.to <= buildTimeline(reel).ctaStart / 30 + 1e-9);
  assert.ok(ends);
});

test('Hinglish captions keep Hindi phrases together', () => {
  const pages = (line) => captionPages(wordTimings({seconds: 4, line}, null), 4).map((p) => p.words.map((w) => w.text).join(' '));
  assert.deepEqual(pages('Hum har cover aapke *size* ka *stitch* karte hain.'), ['Hum har cover', 'aapke size ka', 'stitch karte hain.']);
  assert.deepEqual(pages('Is weekend hamari *free class* join karo.'), ['Is weekend', 'hamari free class', 'join karo.']);
  assert.deepEqual(pages('aur Sunday ko special *menu* milta hai.'), ['aur Sunday ko', 'special menu', 'milta hai.']);
  // A page may not start with a word that closes the phrase before it.
  assert.equal(breaksMidPhrase({words: [{text: 'se'}, {text: 'start'}, {text: 'hota'}]}), true);
  assert.equal(breaksMidPhrase({words: [{text: 'apni'}]}, true), true);
});

test('stars may hold several words', () => {
  assert.deepEqual(parseLine('hamari *free class* join').map((w) => w.key), [false, true, true, false]);
});

test('a line written as said matches the transcript; a translation does not', () => {
  const heard = 'hum har kabar aapke size ka stitch karthe hain.'.split(' ');
  assert.ok(heardShare('Hum har cover aapke *size* ka *stitch* karte hain.', heard) >= 0.5);
  assert.ok(heardShare('We *stitch* every cover to your *size*.', heard) < 0.5);
  assert.equal(sounds('karthe'), sounds('karte'));
});

test('a short token never stands alone on a line', () => {
  const g = (x) => glueWords(parseLine(x)).map((w) => w.map((y) => y.text).join(' '));
  assert.deepEqual(g('Visit *Sector 7*,'), ['Visit', 'Sector 7,']);
  assert.ok(g('*6* by *3* da sofa,')[0].startsWith('6 by 3'));
  const hook = layoutBlock('Visit *Sector 7*,', TEXT_BOXES.hook);
  assert.deepEqual(hook.lone, []);
  assert.ok(hook.lines.every((l) => l !== '7,'));
  const sub = layoutBlock('Sector 7 shop, free fabric sample', TEXT_BOXES.sub);
  assert.equal(sub.lines.length, 1);
});

test('caption pages keep number phrases whole', () => {
  const pages = (line, s = 4) => captionPages(wordTimings({seconds: s, line}, null), s).map((p) => p.words.map((w) => w.text).join(' '));
  assert.ok(!pages('Toh aaj hi message karo and do save my below numbers for any order.', 4.8).includes('my below'));
  assert.ok(pages('*40* square feet, bahut achha *fabric* hai,')[0].startsWith('40 square'));
  assert.ok(pages('*6* by *3* da sofa,')[0].startsWith('6 by 3'));
  assert.equal(breaksMidPhrase({words: [{text: 'Price'}, {text: '40'}]}, true, {text: 'square'}), true);
  assert.equal(breaksMidPhrase({words: [{text: 'my'}, {text: 'below'}]}, true, {text: 'numbers'}), true);
});

test('a short hook sits on one line', () => {
  assert.equal(layoutBlock('Visit *Sector 7*', TEXT_BOXES.hook).lines.length, 1);
  assert.ok(layoutBlock('Sofa covers stitched to your size in Kharar', TEXT_BOXES.hook).lines.length > 1);
});

test('Punjabi postpositions and unit pairs stay with their phrase', () => {
  const pages = (line, s = 4) => captionPages(wordTimings({seconds: s, line}, null), s).map((p) => p.words.map((w) => w.text).join(' '));
  assert.ok(pages('*40 square feet* de bahut achhe cover bane, *ghar* te lagde.', 4.3).every((p) => !p.endsWith('square')));
  assert.ok(pages('*6* by *3* de sofa de naal,', 3.9).every((p) => !/^(de|naal)\b/.test(p)));
  assert.equal(breaksMidPhrase({words: [{text: 'busy'}, {text: 'shop'}]}, false, null).toString(), 'false');
  assert.equal(breaksMidPhrase({words: [{text: 'de'}, {text: 'vich.'}]}, false, null), true);
});

test('a cover fits only when its widest line fits the frame, not only its line count', () => {
  const ok = layoutBlock('Shop name in *Town*', TEXT_BOXES.cover);
  assert.ok(ok.fits && ok.widest <= TEXT_BOXES.cover.width);
  // One long word: a single line at the smallest size, still wider than the box.
  const wide = layoutBlock('Visit *averyveryverylongshopname.example* today', TEXT_BOXES.cover);
  assert.ok(wide.lines.length <= TEXT_BOXES.cover.lines);
  assert.ok(wide.widest > TEXT_BOXES.cover.width);
  assert.equal(wide.fits, false);
});
