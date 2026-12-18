// The shape of edit.json. Every time is in seconds on the final timeline; every clip path is
// inside public/ (for example "clips/class-1.mp4"). "spine" as a clip means the cut talking head.

export type Zoom = [number, number];

type Base = {from: number; to: number};

/** The talking head (the spine), with a slow zoom from zoom[0] to zoom[1]. */
export type TalkShot = Base & {type: 'talk'; zoom?: Zoom; grade?: string};
/** Punch-in: the talking head jumps in on a key word (zoom[0] to zoom[1] in about 0.2 s). */
export type PunchShot = Base & {type: 'punch'; zoom?: Zoom};
/** Your own B-roll, full frame, with a slow push. */
export type BrollShot = Base & {type: 'broll'; clip: string; clipFrom?: number; zoom?: Zoom; grade?: string};
/** Raw vs edited: the raw take of the same words, in sync, wiped into the finished frame. */
export type WipeShot = Base & {
  type: 'wipe';
  raw: string;
  rawFrom?: number;
  labels?: [string, string];
  card?: string;
  zoom?: Zoom;
};
/** Picture-in-picture. window "talk": B-roll full frame, you in the window. window "broll": the other way round. */
export type PipShot = Base & {
  type: 'pip';
  clip: string;
  clipFrom?: number;
  window: 'talk' | 'broll';
  box?: {x: number; y: number; w: number; h: number};
};
/** One box of the letterbox. y is the clip's row shown at the box's top edge. */
export type BoxSource = {clip: string; clipFrom?: number; y?: number};
/** Letterbox: a cinematic band with a slow push, and real running video in the boxes above and below. */
export type LetterboxShot = Base & {
  type: 'letterbox';
  band: BoxSource;
  top: BoxSource;
  bottom: BoxSource;
  bandTop?: number;
  bandHeight?: number;
};
/** The end card: the call to action over the talking head. */
export type EndShot = Base & {type: 'end'; zoom?: Zoom};

export type Shot = TalkShot | PunchShot | BrollShot | WipeShot | PipShot | LetterboxShot | EndShot;

/** One spoken word, as said, with its time in the spine. key: highlight it. */
export type Word = {text: string; start: number; end: number; key?: boolean};

/** A plain fact card. top is its top edge in px; keep it inside y 270 to 1248 and off the face. */
export type Card = {from: number; to: number; top: number; lines: string[]};

export type Edit = {
  /** The cut talking head with its sound, in public/ (made by tools/build_spine.py). */
  spine: string;
  /** Highlight colour. */
  accent?: string;
  /** Where your face sits in the spine: zooms centre on it, cards keep off it. */
  face?: {x: number; eyesY: number; mouthY: number};
  shots: Shot[];
  words: Word[];
  cards?: Card[];
  cta: {text: string; sub?: string};
};
