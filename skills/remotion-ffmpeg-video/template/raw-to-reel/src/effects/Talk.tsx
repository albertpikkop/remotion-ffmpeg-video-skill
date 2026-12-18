// The talking head and the punch-in. Each shot sits in its own Sequence, so the spine is trimmed
// by the shot's start to stay in sync with the voice, which plays once for the whole reel.
import React from 'react';
import {AbsoluteFill, OffthreadVideo, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {pop} from '../theme';
import {faceOrigin, src, toFrames, zoomAt} from '../media';
import type {Edit, Zoom} from '../types';

/** The spine, in sync with the timeline, scaled around the face. */
export const Spine: React.FC<{edit: Edit; at: number; scale: number; grade?: string}> = ({edit, at, scale, grade}) => (
  <AbsoluteFill style={{transform: `scale(${scale})`, transformOrigin: faceOrigin(edit), filter: grade}}>
    <OffthreadVideo src={src(edit, 'spine')} muted trimBefore={toFrames(at)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
  </AbsoluteFill>
);

/** A slow zoom across the shot: something keeps changing even inside one take. */
export const Talk: React.FC<{edit: Edit; at: number; zoom?: Zoom; grade?: string}> = ({edit, at, zoom, grade}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  return <Spine edit={edit} at={at} scale={zoomAt(zoom, frame / durationInFrames, [1.06, 1.09])} grade={grade} />;
};

/** Punch-in: a fast spring into a tighter frame on a key word, then hold. */
export const PunchIn: React.FC<{edit: Edit; at: number; zoom?: Zoom}> = ({edit, at, zoom}) => {
  const frame = useCurrentFrame();
  const [a, b] = zoom ?? [1.06, 1.32];
  const p = pop(frame, 0, 6);
  const scale = interpolate(p, [0, 1], [a, b]);
  return <Spine edit={edit} at={at} scale={scale} />;
};
