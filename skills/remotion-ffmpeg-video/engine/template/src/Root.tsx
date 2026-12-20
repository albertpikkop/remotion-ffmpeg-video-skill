import React from 'react';
import {Composition} from 'remotion';
import {Reel} from './Reel';
import type {ReelProps} from './types';

const DEFAULT_PROPS: ReelProps = {
  fps: 30,
  width: 1080,
  height: 1920,
  durationInFrames: 900,
  spineFile: 'spine.mp4',
  captionY: 1255,
  faceTrack: [[0, 540, 845]],
  shots: [{t0: 0, t1: 30, kind: 'talking', scaleFrom: 1.2, scaleTo: 1.24, panX: 540, panY: 785}],
  factCards: [],
  captions: [],
  endCta: null,
};

export const Root: React.FC = () => (
  <Composition
    id="Reel"
    component={Reel}
    durationInFrames={DEFAULT_PROPS.durationInFrames}
    fps={DEFAULT_PROPS.fps}
    width={DEFAULT_PROPS.width}
    height={DEFAULT_PROPS.height}
    defaultProps={DEFAULT_PROPS}
    calculateMetadata={({props}) => ({
      durationInFrames: Math.max(1, Math.round(props.durationInFrames)),
      fps: props.fps || 30,
      width: props.width || 1080,
      height: props.height || 1920,
    })}
  />
);
