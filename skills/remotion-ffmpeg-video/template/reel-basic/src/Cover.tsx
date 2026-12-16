import React from 'react';
import {AbsoluteFill, staticFile, useVideoConfig} from 'remotion';
import {Video} from '@remotion/media';
import {FONT} from './font';
import {parseLine} from './timeline.mjs';
import type {ReelProps} from './types';

/** One clear frame from a clip with 3 to 6 words naming the thing. */
export const Cover: React.FC<ReelProps> = ({cover, accent}) => {
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{backgroundColor: 'black'}}>
      <Video src={staticFile(`clips/${cover.clip}`)} trimBefore={Math.round(cover.at * fps)} objectFit="cover" muted style={{width: '100%', height: '100%'}} />
      <AbsoluteFill style={{background: 'linear-gradient(180deg, rgba(0,0,0,0) 30%, rgba(0,0,0,0.55) 55%, rgba(0,0,0,0) 80%)'}} />
      <AbsoluteFill style={{justifyContent: 'center', alignItems: 'center', padding: '0 90px'}}>
        <div style={{fontFamily: FONT, fontWeight: 800, fontSize: 132, lineHeight: 1.02, textAlign: 'center', color: 'white', textShadow: '0 6px 0 rgba(0,0,0,0.6), 0 0 30px rgba(0,0,0,0.6)'}}>
          {parseLine(cover.text).map((w, i) => (
            <span key={i} style={{color: w.key ? accent || '#FFD400' : 'white', display: 'inline-block', margin: '0 0.12em'}}>
              {w.text}
            </span>
          ))}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
