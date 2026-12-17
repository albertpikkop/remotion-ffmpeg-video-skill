// The one clock for the reel. Plain JavaScript so the Remotion bundle and the Node check
// script (scripts/check-reel.mjs) use the same rules. Seconds in the data, frames once here.

export const FPS = 30;
export const WIDTH = 1080;
export const HEIGHT = 1920;
export const MAX_SECONDS = 29.5;
export const HOOK_SECONDS = 1.5;
export const MAX_GAP_SECONDS = 3;
// A punch-in on any stretch of one shot longer than this, so the picture keeps changing.
export const PUNCH_EVERY = 2.4;
// The end card is its own segment after the last shot: a solid card, so no footage, caption,
// fact card or label can show under it.
export const CTA_SECONDS = 2.5;

// Where each text layer sits on the 1080 by 1920 frame (pixels from the top). The components
// draw at these places and the check tests them for overlap, so the two cannot drift apart.
export const LAYOUT = {
  guide: {top: 130, bottom: 230},
  fact: (i) => ({top: 330 + i * 250, bottom: 330 + i * 250 + 210}),
  hook: {top: 560, bottom: 1010},
  captions: {top: 1180, bottom: 1380},
  cta: {top: 0, bottom: HEIGHT},
};

/**
 * "Sofa covers in *Kharar*?" -> [{text:"Sofa"...}, {text:"Kharar?", key:true}]
 * Stars may hold several words: "*free class*" marks both.
 */
export function parseLine(line) {
  const words = [];
  let inStar = false;
  for (const raw of String(line || '').trim().split(/\s+/)) {
    if (!raw) continue;
    const stars = (raw.match(/\*/g) || []).length;
    const opens = raw.startsWith('*') || /^[("']\*/.test(raw);
    const key = inStar || stars > 0;
    if (opens && stars % 2 === 1) inStar = true;
    else if (inStar && stars % 2 === 1) inStar = false;
    words.push({text: raw.replace(/\*/g, ''), key});
  }
  return words;
}

export const plainText = (line) => parseLine(line).map((w) => w.text).join(' ');

/** Shot boundaries in frames. Rounded once from cumulative seconds, so ranges touch. */
export function buildTimeline(reel, fps = FPS) {
  const shots = [];
  let acc = 0;
  for (const [i, s] of (reel.shots || []).entries()) {
    const start = Math.round(acc * fps);
    acc += Number(s.seconds);
    const end = Math.round(acc * fps);
    shots.push({...s, index: i, from: Number(s.from || 0), startFrame: start, frames: end - start, startSec: start / fps});
  }
  const ctaStart = shots.length ? shots[shots.length - 1].startFrame + shots[shots.length - 1].frames : 0;
  const totalFrames = ctaStart + Math.round(CTA_SECONDS * fps);
  return {shots, totalFrames, ctaStart, fps};
}

/** Times (seconds from the shot start) at which the picture punches in or out. */
export function punchTimes(seconds) {
  const out = [];
  const n = Math.floor(seconds / PUNCH_EVERY);
  // Spread the punches evenly inside the shot, never on the cut itself.
  for (let k = 1; k <= n; k++) {
    const t = (seconds * k) / (n + 1);
    if (t > 0.6 && seconds - t > 0.6) out.push(t);
  }
  return out;
}

/**
 * Word timings for one shot, in seconds from the shot start.
 * transcript: [{text, startMs, endMs}] in clip time (from scripts/transcribe.mjs) or null.
 * The corrected line always wins for the words; the transcript only gives the timing.
 */
export function wordTimings(shot, transcript) {
  const words = parseLine(shot.line);
  if (!words.length) return [];
  const from = Number(shot.from || 0);
  const len = Number(shot.seconds);
  const spoken = (transcript || [])
    .map((c) => ({text: String(c.text).trim(), start: c.startMs / 1000 - from, end: c.endMs / 1000 - from}))
    // A word belongs to this shot when its middle falls inside it.
    .filter((c) => c.text && (c.start + c.end) / 2 >= 0 && (c.start + c.end) / 2 < len);
  if (spoken.length === words.length) {
    return words.map((w, i) => ({...w, start: Math.max(0, spoken[i].start), end: Math.min(len, spoken[i].end)}));
  }
  // Word counts differ (the owner corrected the words) or no transcript: share the spoken
  // span out by word length. Without a transcript the span is most of the shot.
  let a = 0.1;
  let b = Math.max(a + 0.3, len - 0.25);
  if (spoken.length) {
    a = Math.max(0, spoken[0].start);
    b = Math.min(len, Math.max(a + 0.3, spoken[spoken.length - 1].end));
  }
  const weights = words.map((w) => w.text.length + 2);
  const total = weights.reduce((x, y) => x + y, 0);
  let t = a;
  return words.map((w, i) => {
    const d = ((b - a) * weights[i]) / total;
    const out = {...w, start: t, end: t + d};
    t += d;
    return out;
  });
}

// Words a caption page should not end on: the phrase goes on after them. English, and the
// Hindi words that lead into a noun ("har cover", "apni shop", "hamari class").
export const WEAK_WORDS = new Set(('a an the and or but so to of in on at for from with by as into onto than '
  + 'our your my his her their its this that these those every each some any no very per '
  + 'is are was were be will can do does we you i it they he she '
  + 'free new fresh special daily weekly monthly extra full first same busy below above rs inr '
  + 'aur ya ki har apna apni apne aapka aapki aapke hamara hamari hamare mera meri mere tera teri tere '
  + 'sirf kuch bahut koi kya jo jab agar yeh ye woh wo '
  + 'achha accha acha achcha achhi acchi achi achchi vadiya badhiya sasta sasti naya nayi rare '
  + 'social digital online local').split(' '));
// Words a caption page should not start with: in Hindi they close the phrase before them
// ("rupaye se", "Sunday ko", "sample ke liye", "phone se hi").
// Punjabi does the same with da, di, de, nu, ton, vich, naal ("sofa de naal", "shop de vich"),
// and a light verb belongs to the word before it ("start karna", "stitch karte hain").
export const TAIL_WORDS = new Set(('ka ki ke ko se mein par pe tak ne liye wala wali wale waala waali waale hi bhi '
  + 'da di de nu nun ton vich naal '
  + 'karna karne karni karo karte karta karti').split(' '));
const bare = (t) => t.toLowerCase().replace(/[^\p{L}\p{M}\p{N}']/gu, '');
const endsPhrase = (t) => /[.,!?;:\u0964]["')]*$/.test(t);
export const MAX_PAGE_WORDS = 4;
export const MAX_PAGE_CHARS = 20;

const isNum = (t) => /\d/.test(t);
// Words that finish a number phrase: "40 square feet", "6 by 3", "Rs 500", "2 BHK".
const UNIT_WORDS = new Set(('by x square sq sqft yard yards yd gaj marla kanal acre feet ft foot inch meter metre km '
  + 'kg gram litre liter rupees rupaye rupee rs lakh lac crore thousand hazaar hundred sau bhk floor percent minutes '
  + 'min hours days din saal years numbers number').split(' '));
/** A short token: 3 letters or fewer, or a number ("5,", "24", "hai."). */
export const isShort = (t) => bare(t).length <= 3;

/** True when a page ending on `last` cuts a number phrase that `next` continues. */
function cutsNumber(last, next) {
  if (!next) return false;
  const a = bare(last), b = bare(next);
  if (isNum(a) && (isNum(b) || UNIT_WORDS.has(b))) return true; // "40 | square feet", "6 | by 3"
  if ((a === 'by' || a === 'x' || a === 'rs' || a === 'inr') && isNum(b)) return true; // "8 by | 24"
  if (a !== 'by' && a !== 'x' && UNIT_WORDS.has(a) && UNIT_WORDS.has(b)) return true; // "40 square | feet"
  return false;
}

/** Cost of one caption page; lower is better. `next` is the word after the page. */
function pageCost(words, next, alone) {
  const chars = words.reduce((n, w) => n + w.text.length, 0) + words.length - 1;
  if (words.length > MAX_PAGE_WORDS || (words.length > 1 && chars > MAX_PAGE_CHARS)) return Infinity;
  // A phrase end (comma, full stop) inside a page means two phrases share it.
  if (words.slice(0, -1).some((w) => endsPhrase(w.text))) return Infinity;
  const last = words[words.length - 1].text;
  let cost = 1;
  if (!endsPhrase(last) && WEAK_WORDS.has(bare(last))) cost += 20;
  if (TAIL_WORDS.has(bare(words[0].text))) cost += 20;
  if (!endsPhrase(last) && cutsNumber(last, next?.text)) cost += 20;
  if (words.length === 1) cost += isShort(words[0].text) && !alone ? 20 : 2;
  return cost;
}

/**
 * Group timed words into caption pages of up to 4 words and 20 characters, broken at phrase
 * ends: never across a comma or full stop, and not after "a", "for", "every" and the like.
 */
export function captionPages(timed, len) {
  const n = timed.length;
  const best = new Array(n + 1).fill(Infinity);
  const from = new Array(n + 1).fill(0);
  best[0] = 0;
  for (let j = 1; j <= n; j++) {
    for (let i = Math.max(0, j - MAX_PAGE_WORDS); i < j; i++) {
      const c = best[i] + pageCost(timed.slice(i, j), timed[j], n === 1);
      if (c < best[j]) { best[j] = c; from[j] = i; }
    }
  }
  const cuts = [];
  for (let j = n; j > 0; j = from[j]) cuts.unshift([from[j], j]);
  const pages = cuts.map(([i, j]) => timed.slice(i, j));
  return pages.map((words, i) => ({
    words,
    start: i === 0 ? 0 : words[0].start,
    end: i + 1 < pages.length ? pages[i + 1][0].start : len,
  }));
}

/** True when a page ends mid-phrase: on a weak word, or with a phrase end inside it. */
export function breaksMidPhrase(page, isFirst = false, next = null, alone = false) {
  const last = page.words[page.words.length - 1].text;
  return page.words.slice(0, -1).some((w) => endsPhrase(w.text))
    || (!endsPhrase(last) && WEAK_WORDS.has(bare(last)))
    || (!isFirst && TAIL_WORDS.has(bare(page.words[0].text)))
    || (!endsPhrase(last) && cutsNumber(last, next?.text))
    || (page.words.length === 1 && isShort(last) && !alone);
}

/**
 * Words joined so a short token never stands alone on a line: "Sector 7," stays together,
 * "6 by 3" stays together, "for sale" stays together. A short linking word joins the word
 * after it; any other short token joins the word before it (or after it when it comes first or
 * the word before ends a phrase); a number joins its unit. Returns groups of words.
 */
export function glueWords(words) {
  const groups = [];
  let carry = [];
  words.forEach((w, i) => {
    const prev = groups[groups.length - 1];
    const prevWord = prev ? prev[prev.length - 1] : null;
    // A short linking word ("for", "a", "to", "ke") leans on the word after it.
    const leadsOn = isShort(w.text) && WEAK_WORDS.has(bare(w.text)) && !endsPhrase(w.text) && i + 1 < words.length;
    if (leadsOn) { carry.push(w); return; }
    const joinPrev = prev && !carry.length && !endsPhrase(prevWord.text) && (
      isShort(w.text) || (isNum(prevWord.text) && UNIT_WORDS.has(bare(w.text))) || cutsNumber(prevWord.text, w.text));
    if (joinPrev) { prev.push(w); return; }
    const group = [...carry, w];
    carry = [];
    // A short token that cannot join backwards waits for the next word.
    if (isShort(w.text) && group.length === 1 && i + 1 < words.length && !endsPhrase(w.text)) { carry = group; return; }
    groups.push(group);
  });
  if (carry.length) {
    if (groups.length) groups[groups.length - 1].push(...carry); else groups.push(carry);
  }
  return groups;
}

// Inter ExtraBold is about 0.6 em per letter on average, plus the space the words carry.
const EM_PER_CHAR = 0.6;
const groupWidth = (g, px) => (g.map((w) => w.text).join(' ').length + 0.4 * g.length) * EM_PER_CHAR * px;

/** Lines as greedy wrapping would make them (the worst case; the renderer balances), with each line's width. */
export function measureLines(words, px, width) {
  const lines = [];
  const widths = [];
  let cur = [];
  let used = 0;
  for (const g of glueWords(words)) {
    const gw = groupWidth(g, px);
    const space = cur.length ? 0.4 * EM_PER_CHAR * px : 0;
    if (cur.length && used + space + gw > width) { lines.push(cur); widths.push(used); cur = []; used = 0; }
    cur.push(...g);
    used += (cur.length > g.length ? space : 0) + gw;
  }
  if (cur.length) { lines.push(cur); widths.push(used); }
  return {lines, widths};
}

/** Lines as greedy wrapping would make them (the worst case; the renderer balances). */
export function wrapLines(words, px, width) {
  return measureLines(words, px, width).lines;
}

/** The largest font size, down to `min`, at which the text fits in `maxLines` lines. */
export function fitFont(words, base, width, maxLines, min = Math.round(base * 0.7)) {
  for (let px = base; px > min; px -= 2) {
    const lines = wrapLines(words, px, width);
    const widest = Math.max(...glueWords(words).map((g) => groupWidth(g, px)));
    if (lines.length <= maxLines && widest <= width) return px;
  }
  return min;
}

/**
 * Font size for a block. A box with `fewest` (a share of its size) takes the fewest lines it
 * can at no less than that share: a short hook sits on one line rather than wrapping a word.
 */
export function fontFor(words, box) {
  if (box.fewest) {
    for (let n = 1; n < box.lines; n++) {
      const px = fitFont(words, box.px, box.width, n, Math.round(box.px * box.fewest));
      if (wrapLines(words, px, box.width).length <= n) return px;
    }
  }
  return fitFont(words, box.px, box.width, box.lines, box.min);
}

/** Text blocks and the place each has, for the check and the components. */
export const TEXT_BOXES = {
  hook: {px: 104, width: 830, lines: 3, fewest: 0.8},
  caption: {px: 84, width: 860, lines: 2, fewest: 0.75},
  fact: {px: 66, width: 684, lines: 2},
  cta: {px: 112, width: 860, lines: 3, fewest: 0.7},
  sub: {px: 58, width: 800, lines: 1, min: 40},
  cover: {px: 132, width: 900, lines: 3, fewest: 0.8},
};

/**
 * Lines of one block, at the size the renderer uses, with any lone short token named. It fits
 * only when it takes no more lines than the box allows AND its widest line is no wider than the
 * box: one long word (a web address, a shop name) stays one line yet runs off the frame.
 */
export function layoutBlock(text, box) {
  const words = parseLine(text);
  const px = fontFor(words, box);
  const {lines, widths} = measureLines(words, px, box.width);
  const lone = words.length > 1 ? lines.filter((l) => l.length === 1 && isShort(l[0].text)).map((l) => l[0].text) : [];
  const widest = Math.round(Math.max(0, ...widths));
  return {px, lines: lines.map((l) => l.map((w) => w.text).join(' ')), lone, widest,
    fits: lines.length <= box.lines && widest <= box.width};
}

/** Spelling-blind form of a Roman Hinglish word: karthe = karte, bahot = bahut, aap = ap. */
export function sounds(word) {
  return bare(word)
    .replace(/([bcdfgjklmnpqrstvwxyz])h/g, '$1')
    .replace(/w/g, 'v').replace(/z/g, 'j').replace(/q/g, 'k')
    .replace(/ee|ii/g, 'i').replace(/oo|uu/g, 'u').replace(/aa/g, 'a')
    .replace(/o(?=[^aeiu]|$)/g, 'u')
    .replace(/(.)\1+/g, '$1')
    .replace(/n(?=[^aeiou]|$)/g, '');
}

/**
 * Words whisper heard inside one shot (by each word's middle), in clip order. `pad` widens the
 * shot on both sides: whisper's word times can be 0.3 s off, so the match check uses 0.3.
 */
export function heardInShot(shot, transcript, pad = 0) {
  const from = Number(shot.from || 0);
  const len = Number(shot.seconds);
  return (transcript || []).filter((c) => {
    const mid = (c.startMs + c.endMs) / 2000 - from;
    return mid >= -pad && mid < len + pad;
  }).map((c) => String(c.text).trim()).filter(Boolean);
}

function editDistance(a, b) {
  const d = Array.from({length: a.length + 1}, (_, i) => [i, ...new Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++)
    for (let j = 1; j <= b.length; j++)
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
  return d[a.length][b.length];
}
const alike = (a, b) => a === b || (Math.min(a.length, b.length) >= 3 && editDistance(a, b) <= 1);

/** Share of the line's words that were heard (same sound, any spelling). 1 when nothing was heard. */
export function heardShare(line, heard) {
  const words = parseLine(line).map((w) => sounds(w.text)).filter(Boolean);
  if (!words.length || !heard.length) return 1;
  const pool = heard.map(sounds);
  let hit = 0;
  for (const w of words) {
    const i = pool.findIndex((h) => alike(w, h));
    if (i >= 0) { hit++; pool.splice(i, 1); }
  }
  return hit / words.length;
}

/**
 * Every text layer the reel draws, with its time (seconds) and place (pixels). The Reel
 * component draws from the same rules; the check tests these for overlap.
 */
export function textLayers(reel, transcripts = {}) {
  const {shots, ctaStart, totalFrames, fps} = buildTimeline(reel);
  const layers = [];
  for (const s of shots) {
    const len = s.frames / fps;
    if (s.index === 0) {
      layers.push({name: 'hook', from: s.startSec, to: s.startSec + len, ...LAYOUT.hook});
    } else {
      for (const p of captionPages(wordTimings(s, transcripts[s.clip]), len)) {
        layers.push({name: `shot ${s.index + 1} caption "${p.words.map((w) => w.text).join(' ')}"`, from: s.startSec + p.start, to: s.startSec + p.end, ...LAYOUT.captions});
      }
    }
    (s.facts || []).slice(0, 2).forEach((f, i) => {
      layers.push({name: `shot ${s.index + 1} fact card ${i + 1}`, from: s.startSec + factAt(i), to: s.startSec + len, ...LAYOUT.fact(i)});
    });
  }
  layers.push({name: 'end card', from: ctaStart / fps, to: totalFrames / fps, ...LAYOUT.cta});
  return layers;
}

/** Pairs of text layers on screen at the same time in the same place. */
export function overlaps(layers) {
  const out = [];
  for (let i = 0; i < layers.length; i++) {
    for (let j = i + 1; j < layers.length; j++) {
      const a = layers[i], b = layers[j];
      const time = Math.min(a.to, b.to) - Math.max(a.from, b.from) > 0.001;
      const place = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0;
      if (time && place) out.push([a, b]);
    }
  }
  return out;
}

/**
 * Every moment the picture changes (cut, punch-in, fact card, call to action), in seconds
 * from the reel start. Caption pages are left out on purpose: the check is stricter without them.
 */
export function changeMoments(reel) {
  const {shots, ctaStart, fps} = buildTimeline(reel);
  const m = [0];
  for (const s of shots) {
    m.push(s.startSec);
    for (const t of punchTimes(s.frames / fps)) m.push(s.startSec + t);
    (s.facts || []).forEach((_, i) => m.push(s.startSec + factAt(i)));
  }
  m.push(ctaStart / fps);
  return [...new Set(m.map((x) => Math.round(x * 1000) / 1000))].sort((x, y) => x - y);
}

export const factAt = (i) => 0.3 + i * 0.9;
