import React from 'react';
import {CalculateMetadataFunction, Composition, Still, staticFile} from 'remotion';
import {Reel} from './Reel';
import {Cover} from './Cover';
import {loadFont} from './font';
import {FPS, HEIGHT, WIDTH, buildTimeline} from './timeline.mjs';
import type {Caption, ReelProps} from './types';
import example from '../reel.json';

loadFont();

// Duration comes from the shots. Word timings come from public/captions/index.json, which
// scripts/transcribe.mjs fills; the template ships it empty ({}), and then timings are shared out.
const calculateMetadata: CalculateMetadataFunction<ReelProps> = async ({props}) => {
  let transcripts: Record<string, Caption[] | null> = {};
  try {
    transcripts = (await (await fetch(staticFile('captions/index.json'))).json()) as Record<string, Caption[]>;
  } catch {
    transcripts = {};
  }
  return {durationInFrames: buildTimeline(props).totalFrames, props: {...props, transcripts}};
};

export const RemotionRoot: React.FC = () => (
  <>
    <Composition
      id="Reel"
      component={Reel}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FPS * 24}
      defaultProps={example as ReelProps}
      calculateMetadata={calculateMetadata}
    />
    <Still id="Cover" component={Cover} width={WIDTH} height={HEIGHT} defaultProps={example as ReelProps} />
  </>
);
