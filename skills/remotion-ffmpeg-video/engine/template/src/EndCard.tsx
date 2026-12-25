import React from 'react';
import {AbsoluteFill, Easing, Img, continueRender, delayRender, interpolate, staticFile, useCurrentFrame} from 'remotion';
import type {EndCtaSpec} from './types';

const HEAD_FONT = 'InterReelBlack';
const TEXT_FONT = 'InterReel';
const LEFT = 65; // free of Instagram's edges
const TOP = 330; // and of its top row
const DEFAULT_LOGO_WIDTH = 330;

const TAGLINE_SIZE = 80;
const TAGLINE: React.CSSProperties = {fontFamily: HEAD_FONT, lineHeight: 1.1, letterSpacing: '-0.02em', whiteSpace: 'pre-line'};
const SMALL_LINE: React.CSSProperties = {letterSpacing: '0', wordSpacing: '0.06em'}; // tight setting is for big type
const EVEN_LINES = {textWrap: 'balance'} as React.CSSProperties; // no single word left over on the last line

let fontAsked = false;
const loadCardFont = () => {
  if (fontAsked || typeof document === 'undefined') return;
  fontAsked = true;
  const handle = delayRender('end card font');
  new FontFace(HEAD_FONT, `url(${staticFile('fonts/Inter-Black.ttf')}) format('truetype')`).load().then((face) => {
    document.fonts.add(face);
    continueRender(handle);
  });
};

/** "Do the work ==the right way==": the marked words take the accent colour. */
const marked = (line: string, accent: string): React.ReactNode[] =>
  line.split('==').map((part, i) => (
    <span key={i} style={i % 2 ? {color: accent} : undefined}>
      {part}
    </span>
  ));

type EndCardProps = {cta: EndCtaSpec; logoFile?: string; fps: number; width: number; height: number};

/** A plain card in one solid colour, with no footage under it: who, what he offers, where, and what to press. */
export const SolidEndCard: React.FC<EndCardProps> = ({cta, logoFile, fps, width, height}) => {
  loadCardFont();
  const local = useCurrentFrame() - Math.round(cta.start_s * fps);
  if (local < 0) return null;
  const bg = cta.bgColor ?? '#0E1014';
  const fg = cta.textColor ?? '#FAF1E4';
  const accent = cta.accentColor ?? '#E78B2F';
  const logo = cta.logoFile ?? logoFile;
  // Logo and first line are there from the first picture of the card; the rest follows within half a second
  const step = (delay: number): React.CSSProperties => {
    const p = interpolate(local, [delay, delay + 7], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)});
    return {opacity: p, transform: `translateY(${((1 - p) * 18).toFixed(2)}px)`};
  };
  const bob = 9 * Math.sin((local / fps) * Math.PI * 2 * 0.9);
  const taglineSize = cta.taglineSize ?? TAGLINE_SIZE;
  const button = cta.button ?? true;
  const lastLine: React.CSSProperties = button
    ? {background: accent, color: bg, fontSize: 46, borderRadius: 999, padding: '24px 46px'}
    : {color: accent, fontSize: 58};
  return (
    <AbsoluteFill style={{background: bg, width, height, fontFamily: TEXT_FONT}}>
      <div style={{position: 'absolute', left: LEFT, right: LEFT, top: TOP}}>
        {logo ? <Img src={staticFile(logo)} style={{width: cta.logoWidth ?? DEFAULT_LOGO_WIDTH, height: 'auto', display: 'block'}} /> : null}
        {cta.tagline ? <div style={{...TAGLINE, ...(taglineSize < TAGLINE_SIZE ? SMALL_LINE : {}), fontSize: taglineSize, marginTop: Math.round(taglineSize * 0.55), color: fg}}>{marked(cta.tagline, accent)}</div> : null}
        <div
          style={{
            fontFamily: HEAD_FONT,
            fontSize: cta.titleSize ?? (cta.tagline ? 104 : 120),
            lineHeight: 1.04,
            letterSpacing: '-0.02em',
            color: fg,
            marginTop: cta.tagline && taglineSize >= TAGLINE_SIZE ? 58 : 84,
            ...EVEN_LINES,
            ...(cta.tagline ? step(2) : {}),
          }}
        >
          {marked(cta.title, accent)}
        </div>
        {cta.sub ? <div style={{fontSize: 42, fontWeight: 700, lineHeight: 1.25, color: fg, marginTop: 34, ...step(5)}}>{cta.sub}</div> : null}
        <div style={{display: 'flex', alignItems: 'center', gap: 34, marginTop: 60, ...step(8)}}>
          <div style={{fontWeight: 800, ...lastLine}}>{cta.url ?? cta.handle}</div>
          <svg width={64} height={84} viewBox="0 0 64 84" style={{transform: `translateY(${bob.toFixed(2)}px)`}}>
            <path d="M32 4 V74 M8 50 L32 76 L56 50" fill="none" stroke={accent} strokeWidth={9} strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
      </div>
    </AbsoluteFill>
  );
};
