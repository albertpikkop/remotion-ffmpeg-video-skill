// Your own footage, full frame, edge to edge, with a slow push. Never a still picture.
import React from 'react';
import {AbsoluteFill, OffthreadVideo, useCurrentFrame, useVideoConfig} from 'remotion';
import {DARK} from '../theme';
import {src, toFrames, zoomAt} from '../media';
import type {BrollShot, Edit} from '../types';

export const Clip: React.FC<{edit: Edit; clip: string; clipFrom?: number; style?: React.CSSProperties}> = ({edit, clip, clipFrom, style}) => (
  <OffthreadVideo src={src(edit, clip)} muted trimBefore={toFrames(clipFrom)} style={{width: '100%', height: '100%', objectFit: 'cover', ...style}} />
);

export const Broll: React.FC<{edit: Edit; shot: BrollShot}> = ({edit, shot}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const z = zoomAt(shot.zoom, frame / durationInFrames, [1.0, 1.05]);
  return (
    <AbsoluteFill style={{background: DARK, overflow: 'hidden'}}>
      <AbsoluteFill style={{transform: `scale(${z})`, filter: shot.grade}}>
        <Clip edit={edit} clip={shot.clip} clipFrom={shot.clipFrom} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
