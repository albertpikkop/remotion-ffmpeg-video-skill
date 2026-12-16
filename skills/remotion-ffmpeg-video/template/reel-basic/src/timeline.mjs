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
export const CTA_SECONDS = 3;

/** "Sofa covers in *Kharar*?" -> [{text:"Sofa"...}, {text:"Kharar?", key:true}] */
export function parseLine(line) {
  const words = [];
  for (const raw of String(line || '').trim().split(/\s+/)) {
    if (!raw) continue;
    const key = /\*[^*]+\*/.test(raw);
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
  const totalFrames = shots.length ? shots[shots.length - 1].startFrame + shots[shots.length - 1].frames : fps;
  const ctaFrames = Math.min(Math.round(CTA_SECONDS * fps), totalFrames);
  return {shots, totalFrames, ctaStart: totalFrames - ctaFrames, fps};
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

/** Group timed words into caption pages of at most 3 words or 18 characters. */
export function captionPages(timed, len) {
  const pages = [];
  let cur = [];
  for (const w of timed) {
    const chars = cur.reduce((n, x) => n + x.text.length + 1, 0) + w.text.length;
    if (cur.length && (cur.length >= 3 || chars > 18)) {
      pages.push(cur);
      cur = [];
    }
    cur.push(w);
  }
  if (cur.length) pages.push(cur);
  return pages.map((words, i) => ({
    words,
    start: i === 0 ? 0 : words[0].start,
    end: i + 1 < pages.length ? pages[i + 1][0].start : len,
  }));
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
