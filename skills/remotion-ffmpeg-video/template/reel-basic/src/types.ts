export type Shot = {
  /** File name inside public/clips, made by scripts/prep_clips.py. */
  clip: string;
  /** Seconds to skip at the start of the clip (silence, a shaky start). */
  from?: number;
  /** How long this shot stays on screen, in seconds. */
  seconds: number;
  /** What is said in this shot. Wrap key words in stars: *Kharar*. */
  line: string;
  /** What speech-to-text heard (scripts/heard-lines.mjs). Reference only; never shown. */
  heard?: string;
  /** The owner confirmed the line is what they said, when speech-to-text heard it differently. */
  said?: boolean;
  /** One or two short, true facts shown as sticky notes on this shot. */
  facts?: string[];
};

export type Word = {text: string; key: boolean; start: number; end: number};
export type Caption = {text: string; startMs: number; endMs: number};

export type ReelProps = {
  /** Highlight colour for key words. */
  accent?: string;
  shots: Shot[];
  cta: {text: string; sub?: string};
  cover: {clip: string; at: number; text: string};
  /** Test mode: show which shot and clip time is on screen. Never on for a real reel. */
  guide?: boolean;
  /** Filled in by calculateMetadata from public/captions/<clip>.json, when present. */
  transcripts?: Record<string, Caption[] | null>;
};
