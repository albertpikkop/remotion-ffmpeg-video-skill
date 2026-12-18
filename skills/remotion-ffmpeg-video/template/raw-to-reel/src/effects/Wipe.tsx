// Raw vs edited. The raw take of the same words (no grade, no captions, no zoom) sits left of a
// moving line; the finished frame comes in from the right, holds half and half, then takes over.
import React from 'react';
import {AbsoluteFill, Easing, OffthreadVideo, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {ACCENT, EDGE, EDIT_GRADE, FONT, INK, PAPER, SHADOW, pop} from '../theme';
import {FPS, SAFE_TOP, WIDTH} from '../rules.mjs';
import {src, toFrames} from '../media';
import {Talk} from './Talk';
import type {Edit, WipeShot} from '../types';

/** Line position over the shot, as [share of the shot, x]: full raw, slide to half, hold, slide out. */
const KEYS: [number, number][] = [
  [0, WIDTH],
  [0.18, WIDTH],
  [0.42, WIDTH / 2],
  [0.72, WIDTH / 2],
  [0.95, 0],
];
/** Labels sit just above the safe area's bottom, under the captions. */
const LABEL_TOP = 1170;

export const wipeX = (progress: number) => {
  for (let i = 0; i < KEYS.length - 1; i++) {
    const [a, xa] = KEYS[i];
    const [b, xb] = KEYS[i + 1];
    if (progress <= b) return interpolate(progress, [a, b], [xa, xb], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.inOut(Easing.cubic)});
  }
  return 0;
};

const Label: React.FC<{text: string; hi: boolean; side: 'left' | 'right'; show: number}> = ({text, hi, side, show}) => (
  <div style={{position: 'absolute', top: LABEL_TOP, [side]: 32, opacity: show, transform: `scale(${0.85 + 0.15 * show})`}}>
    <div style={{background: hi ? ACCENT : PAPER, color: INK, borderRadius: 20, padding: '4px 22px', fontFamily: FONT, fontWeight: 800, fontSize: 44, boxShadow: SHADOW}}>
      {text}
    </div>
  </div>
);

export const Wipe: React.FC<{edit: Edit; shot: WipeShot}> = ({edit, shot}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const x = wipeX(frame / durationInFrames);
  const [rawLabel, editLabel] = shot.labels ?? ['Raw', 'Edited'];
  const rawShow = interpolate(x, [240, 420], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const editShow = interpolate(WIDTH - x, [300, 480], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const cardShow = pop(frame, Math.round(0.2 * FPS), 8);
  return (
    <AbsoluteFill>
      <Talk edit={edit} at={shot.from} zoom={shot.zoom ?? [1.12, 1.15]} grade={EDIT_GRADE} />
      <AbsoluteFill style={{clipPath: `inset(0 ${WIDTH - x}px 0 0)`}}>
        <OffthreadVideo src={src(edit, shot.raw)} muted trimBefore={toFrames(shot.rawFrom)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      </AbsoluteFill>
      {x > 0.5 && x < WIDTH - 0.5 ? (
        <div style={{position: 'absolute', top: 0, left: x - 4, width: 8, height: '100%', background: EDGE, boxShadow: '0 0 18px rgba(0,0,0,0.55)'}} />
      ) : null}
      <Label text={rawLabel} hi={false} side="left" show={rawShow} />
      <Label text={editLabel} hi side="right" show={editShow} />
      {shot.card ? (
        <div style={{position: 'absolute', top: SAFE_TOP + 18, width: '100%', display: 'flex', justifyContent: 'center', opacity: cardShow}}>
          <div style={{background: PAPER, color: INK, borderRadius: 26, padding: '12px 30px', fontFamily: FONT, fontWeight: 800, fontSize: 52, boxShadow: SHADOW, maxWidth: 980, textAlign: 'center'}}>
            {shot.card}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
