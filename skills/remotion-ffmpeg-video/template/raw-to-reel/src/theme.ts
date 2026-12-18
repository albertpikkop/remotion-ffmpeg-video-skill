// Colours, the font name and the shared spring. Change the look here, not in the components.
import {spring} from 'remotion';
import {FPS} from './rules.mjs';

export const ACCENT = '#ffe56b';
export const INK = '#1b1a17';
export const PAPER = '#f4efe4';
export const DARK = '#0e1014';
export const EDGE = '#ffffff';
export const FONT = 'InterReel';
/** The "Edited" side of the raw vs edited wipe: a light grade, so the difference shows. */
export const EDIT_GRADE = 'contrast(1.08) saturate(1.14) brightness(1.03)';
export const SHADOW = '0 14px 40px rgba(0,0,0,0.42)';
export const TEXT_SHADOW = '0 3px 0 rgba(0,0,0,0.35), 0 4px 14px rgba(0,0,0,0.7), 0 0 34px rgba(0,0,0,0.5)';

/** 0 to 1 over a few frames from `start`: how cards, labels and windows pop on. */
export const pop = (frame: number, start: number, dur = 7) =>
  spring({frame: frame - start, fps: FPS, config: {damping: 14, stiffness: 220, mass: 0.6}, durationInFrames: dur});
