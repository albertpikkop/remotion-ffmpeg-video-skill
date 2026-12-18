// Plain fact cards and the end card. Only facts you can show proof of: a place, a date, a number
// with its source. Placed shot by shot, inside the safe area, never over the eyes or mouth.
import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {ACCENT, FONT, INK, PAPER, SHADOW, pop} from './theme';
import {CARD_LINE_PX, CARD_PAD_PX, FPS, SAFE_TOP} from './rules.mjs';
import type {Card, Edit} from './types';

const Panel: React.FC<{top: number; show: number; children: React.ReactNode}> = ({top, show, children}) => (
  <div style={{position: 'absolute', top, left: 0, width: '100%', display: 'flex', justifyContent: 'center', opacity: show, transform: `scale(${0.9 + 0.1 * show})`, transformOrigin: 'center top'}}>
    <div style={{background: PAPER, color: INK, borderRadius: 28, padding: `${CARD_PAD_PX}px 36px`, fontFamily: FONT, fontWeight: 800, boxShadow: SHADOW, textAlign: 'center', maxWidth: 1000}}>
      {children}
    </div>
  </div>
);

const FactCard: React.FC<{card: Card}> = ({card}) => {
  const frame = useCurrentFrame();
  const start = Math.round(card.from * FPS);
  const end = Math.round(card.to * FPS);
  if (frame < start || frame >= end) return null;
  const show = Math.min(pop(frame, start, 8), interpolate(frame, [end - 3, end], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}));
  return (
    <Panel top={card.top} show={show}>
      {card.lines.map((l, i) => (
        <div key={i} style={{fontSize: CARD_LINE_PX, lineHeight: 1.15}}>{l}</div>
      ))}
    </Panel>
  );
};

export const Cards: React.FC<{edit: Edit}> = ({edit}) => (
  <>
    {(edit.cards ?? []).map((c, i) => (
      <FactCard key={i} card={c} />
    ))}
  </>
);

export const EndCard: React.FC<{edit: Edit}> = ({edit}) => {
  const frame = useCurrentFrame();
  const end = edit.shots[edit.shots.length - 1];
  const start = Math.round(end.from * FPS);
  if (frame < start) return null;
  const accent = edit.accent ?? ACCENT;
  return (
    <Panel top={SAFE_TOP + 30} show={pop(frame, start, 8)}>
      <div style={{fontSize: 72, lineHeight: 1.1, letterSpacing: -1}}>
        <span style={{background: accent, padding: '0 12px', borderRadius: 10}}>{edit.cta.text}</span>
      </div>
      {edit.cta.sub ? <div style={{fontSize: 40, color: '#4a463f', marginTop: 8}}>{edit.cta.sub}</div> : null}
    </Panel>
  );
};
