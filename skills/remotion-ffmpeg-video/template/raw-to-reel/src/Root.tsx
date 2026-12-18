import React from 'react';
import {CalculateMetadataFunction, Composition} from 'remotion';
import {Reel} from './Reel';
import {loadFont} from './font';
import {FPS, HEIGHT, WIDTH, checkEdit, totalSeconds} from './rules.mjs';
import type {Edit} from './types';
import example from '../edit.example.json';

loadFont();

// The length comes from the shots. An edit that breaks a rule is refused before any frame is drawn.
const calculateMetadata: CalculateMetadataFunction<Edit> = async ({props}) => {
  const {errors} = checkEdit(props);
  if (errors.length) throw new Error(`edit.json breaks ${errors.length} rule(s):\n- ${errors.join('\n- ')}`);
  return {durationInFrames: Math.round(totalSeconds(props) * FPS)};
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="RawToReel"
    component={Reel}
    width={WIDTH}
    height={HEIGHT}
    fps={FPS}
    durationInFrames={FPS * 36}
    defaultProps={example as Edit}
    calculateMetadata={calculateMetadata}
  />
);
