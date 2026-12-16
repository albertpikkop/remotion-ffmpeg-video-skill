import React from 'react';
import {glueWords} from './timeline.mjs';

type W = {text: string; key: boolean; start?: number; end?: number};

/**
 * Words drawn in groups that never break inside ("Phase 5,", "8 by 24"), with the lines
 * balanced, so no short token is left alone on a line. Key words in the accent colour.
 */
export const Words: React.FC<{words: W[]; accent: string; color?: string; isActive?: (w: W) => boolean}> = ({words, accent, color = 'white', isActive}) => (
  <>
    {(glueWords(words) as W[][]).map((g, gi) => (
      <span key={gi} style={{whiteSpace: 'nowrap', display: 'inline-block'}}>
        {g.map((w, i) => (
          <span
            key={i}
            style={{
              color: w.key ? accent : color,
              display: 'inline-block',
              margin: '0 0.2em',
              transform: isActive?.(w) ? 'scale(1.08)' : 'none',
            }}
          >
            {w.text}
          </span>
        ))}
      </span>
    ))}
  </>
);

/** Balanced wrapping: lines of similar length instead of a long line and a short one. */
export const BALANCE = {textWrap: 'balance'} as React.CSSProperties;
