// The Raw to Reel rules, in one place. Used by the composition (calculateMetadata refuses an edit
// that breaks them) and by `npm run check`. Pure JavaScript, no packages, so `npm test` runs
// without node_modules. Every time in edit.json is in seconds on the final timeline.

export const FPS = 30;
export const WIDTH = 1080;
export const HEIGHT = 1920;
/** Meta's safe area on 1080x1920: text outside it can sit under the app's own buttons. */
export const SAFE_TOP = 270;
export const SAFE_BOTTOM = 1248;
export const MIN_SECONDS = 30;
export const MAX_SECONDS = 50;
export const HOOK_BY_S = 1.5;
export const MAX_SHOT_S = 3;
export const EFFECT_MIN_S = 1.5;
export const EFFECT_MAX_S = 3;
export const END_TAIL_S = 0.5;
/** Caption block: centred on this line, tall enough for one line of 80 px text. */
export const CAPTION_Y = 1110;
export const CAPTION_SIZE = 80;
export const CARD_LINE_PX = 64;
export const CARD_PAD_PX = 26;

const SHOT_TYPES = new Set(['talk', 'punch', 'broll', 'wipe', 'pip', 'letterbox', 'end']);
const BOX_EFFECTS = new Set(['wipe', 'pip', 'letterbox']);
const STILL = /\.(jpe?g|png|webp|gif|heic|heif|bmp|tiff?|svg)$/i;
const PAGE_BREAK = /[.,!?:;]$/;
const PAGE_MAX_WORDS = 4;
const PAGE_MAX_LETTERS = 22;
const FRAME_S = 1 / FPS;

export const frames = (s) => Math.round(s * FPS);
export const totalSeconds = (edit) => (edit.shots?.length ? edit.shots[edit.shots.length - 1].to : 0);

/** Caption pages of 2 to 4 words, broken after punctuation, each kept on until its words end. */
export function captionPages(words, endAt) {
  const pages = [];
  let cur = [];
  const letters = (list) => list.reduce((n, w) => n + w.text.length + 1, 0);
  for (const w of words) {
    if (cur.length && (cur.length >= PAGE_MAX_WORDS || letters(cur) + w.text.length > PAGE_MAX_LETTERS)) {
      pages.push(cur);
      cur = [];
    }
    cur = [...cur, w];
    if (PAGE_BREAK.test(w.text)) {
      pages.push(cur);
      cur = [];
    }
  }
  if (cur.length) pages.push(cur);
  // A lone word joins the page before it when that page has room: 2 to 4 words at a time.
  const merged = pages.reduce((acc, p) => {
    const prev = acc[acc.length - 1];
    if (p.length === 1 && prev && prev.length < PAGE_MAX_WORDS && !PAGE_BREAK.test(prev[prev.length - 1].text)) {
      return [...acc.slice(0, -1), [...prev, ...p]];
    }
    return [...acc, p];
  }, []);
  return merged.map((p, i) => {
    const next = merged[i + 1];
    const lastEnd = p[p.length - 1].end;
    const end = next ? Math.max(next[0].start, lastEnd) : Math.min(lastEnd + 0.4, endAt ?? lastEnd + 0.4);
    return {start: p[0].start, end, words: p};
  });
}

/** Top and bottom of a fact card, from its top and line count. */
export const cardBox = (card) => ({
  top: card.top,
  bottom: card.top + 2 * CARD_PAD_PX + card.lines.length * Math.round(CARD_LINE_PX * 1.15),
});

const isNum = (x) => typeof x === 'number' && Number.isFinite(x);

function clipsOf(shot) {
  switch (shot.type) {
    case 'broll':
    case 'pip':
      return [['clip', shot.clip]];
    case 'wipe':
      return [['raw', shot.raw]];
    case 'letterbox':
      return [['band', shot.band?.clip], ['top', shot.top?.clip], ['bottom', shot.bottom?.clip]];
    default:
      return [];
  }
}

function checkShots(edit, errors, notes) {
  const shots = edit.shots;
  if (!Array.isArray(shots) || !shots.length) return errors.push('shots: none. Add the shots, in order, from 0 s.');
  shots.forEach((s, i) => {
    const at = `shot ${i + 1} (${s.type})`;
    if (!SHOT_TYPES.has(s.type)) errors.push(`shot ${i + 1}: type "${s.type}" is not one of ${[...SHOT_TYPES].join(', ')}`);
    if (!isNum(s.from) || !isNum(s.to) || s.to <= s.from) return errors.push(`${at}: needs from < to, in seconds`);
    const prevTo = i === 0 ? 0 : shots[i - 1].to;
    if (Math.abs(s.from - prevTo) > FRAME_S / 2) errors.push(`${at}: starts at ${s.from} s, but the shot before ends at ${prevTo} s. No gaps: a gap is a black frame.`);
    for (const [field, clip] of clipsOf(s)) {
      if (typeof clip !== 'string' || !clip) errors.push(`${at}: ${field} needs a clip. Never an empty box.`);
      else if (STILL.test(clip)) errors.push(`${at}: ${field} is a still picture (${clip}). Every box runs real video.`);
    }
    const d = s.to - s.from;
    const moves = Array.isArray(s.zoom) && s.zoom[0] !== s.zoom[1];
    if (s.type !== 'end' && d > MAX_SHOT_S + 1e-6 && !moves) errors.push(`${at}: ${d.toFixed(2)} s with nothing changing. Cut, or add a zoom move: a change every 2 to 3 s.`);
    if (BOX_EFFECTS.has(s.type) && (d < EFFECT_MIN_S - 1e-6 || d > EFFECT_MAX_S + 1e-6)) errors.push(`${at}: an effect lasts ${EFFECT_MIN_S} to ${EFFECT_MAX_S} s, this one ${d.toFixed(2)} s`);
  });
  const last = shots[shots.length - 1];
  if (last.type !== 'end') errors.push('the last shot must be type "end": the call to action');
  const kinds = new Set(shots.filter((s) => BOX_EFFECTS.has(s.type) || s.type === 'punch').map((s) => s.type));
  if (kinds.size < 3) errors.push(`effects: ${kinds.size} kind(s) (${[...kinds].join(', ') || 'none'}). Use 3 or 4 of wipe, pip, letterbox, punch.`);
  const moments = shots.filter((s) => BOX_EFFECTS.has(s.type)).length;
  if (moments > 4) notes.push(`${moments} box effects: more than 4 starts to feel like a demo reel, not an ad`);
  const total = totalSeconds(edit);
  if (total < MIN_SECONDS || total > MAX_SECONDS) errors.push(`length ${total.toFixed(1)} s: aim for ${MIN_SECONDS} to ${MAX_SECONDS} s`);
}

function checkWords(edit, errors) {
  const words = edit.words;
  if (!Array.isArray(words) || !words.length) return errors.push('words: none. Run `npm run words` on the spine, then correct the text.');
  let prev = -1;
  words.forEach((w, i) => {
    if (typeof w.text !== 'string' || !w.text.trim()) errors.push(`word ${i + 1}: empty text`);
    if (!isNum(w.start) || !isNum(w.end) || w.end <= w.start) errors.push(`word ${i + 1} "${w.text}": needs start < end`);
    else if (w.start < prev - 1e-6) errors.push(`word ${i + 1} "${w.text}": starts before the word before it`);
    else prev = w.start;
  });
  if (isNum(words[0]?.start) && words[0].start > HOOK_BY_S) errors.push(`hook: the first word starts at ${words[0].start} s. Speak by ${HOOK_BY_S} s.`);
  const total = totalSeconds(edit);
  const lastEnd = words[words.length - 1]?.end;
  if (isNum(lastEnd) && total - lastEnd < END_TAIL_S - 1e-6) errors.push(`ending: ${(total - lastEnd).toFixed(2)} s after the last word. Keep at least ${END_TAIL_S} s.`);
}

function checkText(edit, errors) {
  if (!edit.cta || typeof edit.cta.text !== 'string' || !edit.cta.text.trim()) errors.push('cta.text: the call to action is missing');
  const face = edit.face;
  (edit.cards ?? []).forEach((c, i) => {
    const at = `card ${i + 1}`;
    if (!Array.isArray(c.lines) || !c.lines.length) return errors.push(`${at}: no lines`);
    if (!isNum(c.from) || !isNum(c.to) || c.to <= c.from) return errors.push(`${at}: needs from < to`);
    if (!isNum(c.top)) return errors.push(`${at}: needs top (px)`);
    const box = cardBox(c);
    if (box.top < SAFE_TOP || box.bottom > SAFE_BOTTOM) errors.push(`${at}: y ${box.top} to ${box.bottom} leaves the safe area (y ${SAFE_TOP} to ${SAFE_BOTTOM})`);
    if (face && isNum(face.eyesY) && isNum(face.mouthY) && box.bottom > face.eyesY - 40 && box.top < face.mouthY + 40) {
      errors.push(`${at}: y ${box.top} to ${box.bottom} covers the eyes or mouth (face y ${face.eyesY} to ${face.mouthY})`);
    }
  });
  if (CAPTION_Y - CAPTION_SIZE < SAFE_TOP || CAPTION_Y + CAPTION_SIZE > SAFE_BOTTOM) errors.push('captions sit outside the safe area');
}

/** Every rule that can be checked before rendering. errors stop the render; notes do not. */
export function checkEdit(edit) {
  const errors = [];
  const notes = [];
  if (!edit || typeof edit !== 'object') return {errors: ['edit.json is not an object'], notes};
  if (typeof edit.spine !== 'string' || !edit.spine) errors.push('spine: the cut talking-head file (with its sound) is missing');
  checkShots(edit, errors, notes);
  checkWords(edit, errors);
  checkText(edit, errors);
  return {errors, notes};
}
