import {staticFile} from 'remotion';
import {FPS} from './rules.mjs';
import type {Edit, Zoom} from './types';

/** A clip path inside public/, or the spine when the clip is "spine". */
export const src = (edit: Edit, clip: string) => staticFile(clip === 'spine' ? edit.spine : clip);
export const toFrames = (s: number | undefined) => Math.round((s ?? 0) * FPS);
export const zoomAt = (zoom: Zoom | undefined, progress: number, fallback: Zoom = [1, 1]) => {
  const [a, b] = zoom ?? fallback;
  return a + (b - a) * Math.min(1, Math.max(0, progress));
};
/** Where zooms centre: your face, or the middle of the frame. */
export const faceOrigin = (edit: Edit) =>
  edit.face ? `${edit.face.x}px ${Math.round((edit.face.eyesY + edit.face.mouthY) / 2)}px` : '50% 40%';
