// The whole reel: the voice once, each shot in its own Sequence, then captions, cards and the end
// card on top, on the reel's own clock.
import React from 'react';
import {AbsoluteFill, Audio, Sequence} from 'remotion';
import {DARK} from './theme';
import {loadFont} from './font';
import {src, toFrames} from './media';
import {Captions} from './Captions';
import {Cards, EndCard} from './Cards';
import {Broll} from './effects/Broll';
import {Letterbox} from './effects/Letterbox';
import {Pip} from './effects/Pip';
import {PunchIn, Talk} from './effects/Talk';
import {Wipe} from './effects/Wipe';
import type {Edit, Shot} from './types';

const ShotView: React.FC<{edit: Edit; shot: Shot}> = ({edit, shot}) => {
  switch (shot.type) {
    case 'talk':
      return <Talk edit={edit} at={shot.from} zoom={shot.zoom} grade={shot.grade} />;
    case 'end':
      return <Talk edit={edit} at={shot.from} zoom={shot.zoom ?? [1.0, 1.02]} />;
    case 'punch':
      return <PunchIn edit={edit} at={shot.from} zoom={shot.zoom} />;
    case 'broll':
      return <Broll edit={edit} shot={shot} />;
    case 'wipe':
      return <Wipe edit={edit} shot={shot} />;
    case 'pip':
      return <Pip edit={edit} shot={shot} />;
    case 'letterbox':
      return <Letterbox edit={edit} shot={shot} />;
    default:
      return null;
  }
};

export const Reel: React.FC<Edit> = (edit) => {
  loadFont();
  return (
    <AbsoluteFill style={{background: DARK}}>
      <Audio src={src(edit, 'spine')} />
      {edit.shots.map((shot, i) => (
        <Sequence key={i} from={toFrames(shot.from)} durationInFrames={toFrames(shot.to) - toFrames(shot.from)} layout="none">
          <AbsoluteFill>
            <ShotView edit={edit} shot={shot} />
          </AbsoluteFill>
        </Sequence>
      ))}
      <Cards edit={edit} />
      <Captions edit={edit} />
      <EndCard edit={edit} />
    </AbsoluteFill>
  );
};
