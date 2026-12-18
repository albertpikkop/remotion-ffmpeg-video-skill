// Word-by-word captions: 2 to 4 words at a time, the word being said lit up, key words in the
// accent colour. Each page stays on until its last word ends. In the raw vs edited wipe the
// captions show only on the edited side: the raw side carries none, that is the point of it.
import React from 'react';
import {useCurrentFrame} from 'remotion';
import {ACCENT, FONT, TEXT_SHADOW, pop} from './theme';
import {CAPTION_SIZE, CAPTION_Y, FPS, WIDTH, captionPages, totalSeconds} from './rules.mjs';
import {wipeX} from './effects/Wipe';
import type {Edit, Shot, Word} from './types';

const shotAt = (edit: Edit, t: number): Shot | undefined => edit.shots.find((s) => t >= s.from && t < s.to);

/** Where the edited side of a wipe starts, or 0 when no wipe is on. */
const clipLeft = (shot: Shot | undefined, t: number) =>
  shot && shot.type === 'wipe' ? wipeX((t - shot.from) / (shot.to - shot.from)) : 0;

const WordSpan: React.FC<{word: Word; now: number; accent: string}> = ({word, now, accent}) => {
  const saying = now >= word.start && now < word.end;
  return (
    <span
      style={{
        color: word.key ? accent : '#fff',
        background: saying ? 'rgba(14,16,20,0.55)' : 'transparent',
        borderRadius: 14,
        padding: '0 10px',
      }}
    >
      {word.text}
    </span>
  );
};

export const Captions: React.FC<{edit: Edit}> = ({edit}) => {
  const frame = useCurrentFrame();
  const t = frame / FPS;
  const endShot = edit.shots[edit.shots.length - 1];
  const pages = captionPages(edit.words, endShot?.from ?? totalSeconds(edit));
  const page = pages.find((p: {start: number; end: number}) => t >= p.start && t < p.end);
  if (!page || (endShot && t >= endShot.from)) return null;
  const shot = shotAt(edit, t);
  const left = clipLeft(shot, t);
  const p = pop(frame, Math.round(page.start * FPS), 5);
  const accent = edit.accent ?? ACCENT;
  return (
    <div style={{position: 'absolute', inset: 0, clipPath: left > 0 ? `inset(0 0 0 ${left}px)` : undefined}}>
      <div
        style={{
          position: 'absolute',
          top: CAPTION_Y - CAPTION_SIZE * 0.62,
          left: 30,
          width: WIDTH - 60,
          textAlign: 'center',
          fontFamily: FONT,
          fontWeight: 800,
          fontSize: CAPTION_SIZE,
          lineHeight: 1.2,
          color: '#fff',
          letterSpacing: -0.5,
          transform: `scale(${0.92 + 0.08 * p})`,
          textShadow: TEXT_SHADOW,
        }}
      >
        <span style={shot?.type === 'letterbox' ? {background: 'rgba(14,16,20,0.62)', borderRadius: 22, padding: '2px 18px 6px'} : undefined}>
          {page.words.map((w: Word, i: number) => (
            <React.Fragment key={i}>
              {i ? ' ' : ''}
              <WordSpan word={w} now={t} accent={accent} />
            </React.Fragment>
          ))}
        </span>
      </div>
    </div>
  );
};
