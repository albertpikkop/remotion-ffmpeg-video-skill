// Letterbox: one real shot as a cinematic band with a slow push, and the boxes above and below it
// running real video, with thin edges between. Never black, blank, a slate or a blur fill.
import React from 'react';
import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {DARK, EDGE} from '../theme';
import {HEIGHT, WIDTH} from '../rules.mjs';
import {Clip} from './Broll';
import {Spine} from './Talk';
import type {BoxSource, Edit, LetterboxShot} from '../types';

const BAND_TOP = 690;
const BAND_H = 540; // a 2:1 band
const GAP = 8;
const EDGE_PX = 5;
const SLIDE_IN = 10; // frames

const Source: React.FC<{edit: Edit; box: BoxSource; at: number}> = ({edit, box, at}) =>
  box.clip === 'spine' ? <Spine edit={edit} at={at + (box.clipFrom ?? 0)} scale={1} /> : <Clip edit={edit} clip={box.clip} clipFrom={box.clipFrom} />;

/** A box showing a full 1080x1920 clip, shifted so row y of the clip sits at the box's top. */
const Box: React.FC<{edit: Edit; box: BoxSource; at: number; top: number; height: number; edge: 'top' | 'bottom'}> = ({edit, box, at, top, height, edge}) => (
  <div
    style={{
      position: 'absolute',
      left: 0,
      top,
      width: WIDTH,
      height,
      overflow: 'hidden',
      boxSizing: 'border-box',
      [edge === 'top' ? 'borderTop' : 'borderBottom']: `${EDGE_PX}px solid ${EDGE}`,
    }}
  >
    <div style={{position: 'absolute', left: 0, top: -(box.y ?? 0), width: WIDTH, height: HEIGHT}}>
      <Source edit={edit} box={box} at={at} />
    </div>
  </div>
);

export const Letterbox: React.FC<{edit: Edit; shot: LetterboxShot}> = ({edit, shot}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const bandTop = shot.bandTop ?? BAND_TOP;
  const bandH = shot.bandHeight ?? BAND_H;
  const e = interpolate(frame, [0, SLIDE_IN], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.inOut(Easing.cubic)});
  const push = interpolate(frame, [SLIDE_IN, durationInFrames], [1.0, 1.05], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const topH = bandTop - GAP;
  const bottomY = bandTop + bandH + GAP;
  return (
    <AbsoluteFill style={{background: DARK, overflow: 'hidden'}}>
      {/* The band clip fills the frame from the first frame (never an empty box) and moves so its
          row y lands on the band's top edge as the boxes slide in over the rest. */}
      <AbsoluteFill style={{transform: `translateY(${(bandTop - (shot.band.y ?? 0)) * e}px) scale(${push})`, transformOrigin: `50% ${shot.band.y ?? 0}px`}}>
        <Source edit={edit} box={shot.band} at={shot.from} />
      </AbsoluteFill>
      <Box edit={edit} box={shot.top} at={shot.from} top={-(topH + EDGE_PX) * (1 - e)} height={topH} edge="bottom" />
      <Box edit={edit} box={shot.bottom} at={shot.from} top={bottomY + (HEIGHT - bottomY + EDGE_PX) * (1 - e)} height={HEIGHT - bottomY} edge="top" />
    </AbsoluteFill>
  );
};
