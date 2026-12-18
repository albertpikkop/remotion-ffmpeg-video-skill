// Picture-in-picture with running video on both sides. window "talk": your B-roll fills the frame
// and you talk in a rounded window. window "broll": you fill the frame and the B-roll runs in the
// window. Never a still photo in either place.
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {DARK, EDGE, pop} from '../theme';
import {WIDTH} from '../rules.mjs';
import {Clip} from './Broll';
import {Spine} from './Talk';
import type {Edit, PipShot} from '../types';

const DEFAULT_BOX = {w: 300, h: 420, y: 600};
const MARGIN = 36;

export const Pip: React.FC<{edit: Edit; shot: PipShot}> = ({edit, shot}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const box = shot.box ?? {x: WIDTH - DEFAULT_BOX.w - MARGIN, y: DEFAULT_BOX.y, w: DEFAULT_BOX.w, h: DEFAULT_BOX.h};
  const p = pop(frame, 2, 8);
  const push = interpolate(frame, [0, durationInFrames], [1.0, 1.07], {extrapolateRight: 'clamp'});
  const youInWindow = shot.window === 'talk';
  const main = youInWindow ? <Clip edit={edit} clip={shot.clip} clipFrom={shot.clipFrom} /> : <Spine edit={edit} at={shot.from} scale={1.0} />;
  const inside = youInWindow ? <Spine edit={edit} at={shot.from} scale={push} /> : <Clip edit={edit} clip={shot.clip} clipFrom={shot.clipFrom} style={{transform: `scale(${push})`}} />;
  return (
    <AbsoluteFill style={{background: DARK}}>
      <AbsoluteFill>{main}</AbsoluteFill>
      <div
        style={{
          position: 'absolute',
          left: box.x,
          top: box.y,
          width: box.w,
          height: box.h,
          borderRadius: 34,
          overflow: 'hidden',
          border: `6px solid ${EDGE}`,
          boxShadow: '0 12px 34px rgba(0,0,0,0.5)',
          transform: `scale(${0.6 + 0.4 * p})`,
          opacity: p,
          background: DARK,
        }}
      >
        <AbsoluteFill>{inside}</AbsoluteFill>
      </div>
    </AbsoluteFill>
  );
};
