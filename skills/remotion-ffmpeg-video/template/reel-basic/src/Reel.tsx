import React from 'react';
import {AbsoluteFill, Easing, interpolate, Sequence, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {Video} from '@remotion/media';
import {FONT} from './font';
import {LAYOUT, TEXT_BOXES, buildTimeline, captionPages, factAt, fitFont, parseLine, punchTimes, wordTimings} from './timeline.mjs';
import {BALANCE, Words} from './Words';
import type {ReelProps, Shot, Word} from './types';

const YELLOW = '#FFD400';
const STICKY = '#FFE66D';

// Text sits inside the area Instagram and Facebook leave clear: away from the top bar,
// the right-hand buttons and the caption at the bottom.
const SAFE = {left: 70, right: 150};

const shadow = '0 4px 0 rgba(0,0,0,0.55), 0 0 24px rgba(0,0,0,0.6)';

/** The clip, filled to 9:16, with a slow drift and a punch-in every couple of seconds. */
const MovingClip: React.FC<{shot: Shot & {index: number}; frames: number}> = ({shot, frames}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const punches = punchTimes(frames / fps);
  let scale = interpolate(frame, [0, frames], [1.0, 1.05], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  punches.forEach((t, i) => {
    const p = spring({frame: frame - Math.round(t * fps), fps, config: {damping: 18, stiffness: 220}, durationInFrames: 8});
    // In, then back out, then in again: each one is a visible change.
    scale += (i % 2 === 0 ? 0.14 : -0.14) * p;
  });
  const originY = shot.index % 2 === 0 ? '42%' : '55%';
  return (
    <AbsoluteFill style={{overflow: 'hidden', backgroundColor: 'black'}}>
      <Video
        src={staticFile(`clips/${shot.clip}`)}
        trimBefore={Math.round((shot.from || 0) * fps)}
        objectFit="cover"
        style={{width: '100%', height: '100%', transform: `scale(${scale})`, transformOrigin: `50% ${originY}`}}
      />
    </AbsoluteFill>
  );
};

/** Shot 1: the opening line is fully on screen from the very first frame. */
const Hook: React.FC<{line: string; accent: string}> = ({line, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  // Starts at 92% size, not at zero: frame 0 already shows every word.
  const s = interpolate(spring({frame, fps, durationInFrames: 10, config: {damping: 14}}), [0, 1], [0.92, 1]);
  return (
    <AbsoluteFill style={{justifyContent: 'flex-start', alignItems: 'center', paddingTop: LAYOUT.hook.top, paddingLeft: SAFE.left, paddingRight: SAFE.right - 40}}>
      <div
        style={{
          fontFamily: FONT,
          fontWeight: 800,
          fontSize: fitFont(parseLine(line), TEXT_BOXES.hook.px, TEXT_BOXES.hook.width, TEXT_BOXES.hook.lines),
          lineHeight: 1.08,
          ...BALANCE,
          textAlign: 'center',
          textShadow: shadow,
          transform: `scale(${s})`,
          backgroundColor: 'rgba(0,0,0,0.38)',
          padding: '26px 34px',
          borderRadius: 28,
        }}
      >
        <Words words={parseLine(line)} accent={accent} />
      </div>
    </AbsoluteFill>
  );
};

/** Word-timed captions, a few words at a time, key words in the accent colour. */
const Captions: React.FC<{words: Word[]; seconds: number; accent: string}> = ({words, seconds, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const pages = captionPages(words, seconds) as {words: Word[]; start: number; end: number}[];
  const page = pages.find((p) => t >= p.start && t < p.end);
  if (!page) return null;
  const pop = spring({frame: frame - Math.round(page.start * fps), fps, durationInFrames: 6, config: {damping: 12}});
  return (
    <AbsoluteFill style={{justifyContent: 'flex-start', alignItems: 'center', paddingTop: LAYOUT.captions.top, paddingLeft: SAFE.left, paddingRight: SAFE.right}}>
      <div
        style={{
          fontFamily: FONT,
          fontWeight: 800,
          fontSize: fitFont(page.words, TEXT_BOXES.caption.px, TEXT_BOXES.caption.width, TEXT_BOXES.caption.lines),
          ...BALANCE,
          lineHeight: 1.1,
          textAlign: 'center',
          textShadow: shadow,
          transform: `scale(${interpolate(pop, [0, 1], [0.85, 1])})`,
        }}
      >
        <Words words={page.words} accent={accent} isActive={(w) => t >= (w.start ?? 0) && t < (w.end ?? 0)} />
      </div>
    </AbsoluteFill>
  );
};

/** A fact as a yellow sticky note that pops on. */
const FactCard: React.FC<{text: string; index: number}> = ({text, index}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = spring({frame, fps, durationInFrames: 10, config: {damping: 11, stiffness: 180}});
  const tilt = index % 2 === 0 ? -3 : 2.5;
  return (
    <AbsoluteFill style={{alignItems: index % 2 === 0 ? 'flex-start' : 'flex-end', paddingTop: LAYOUT.fact(index).top, paddingLeft: SAFE.left + 10, paddingRight: SAFE.right}}>
      <div
        style={{
          fontFamily: FONT,
          fontWeight: 800,
          fontSize: fitFont(parseLine(text), TEXT_BOXES.fact.px, TEXT_BOXES.fact.width, TEXT_BOXES.fact.lines),
          ...BALANCE,
          lineHeight: 1.1,
          color: '#1A1A1A',
          backgroundColor: STICKY,
          padding: '30px 38px 34px',
          maxWidth: 760,
          borderRadius: 6,
          boxShadow: '0 18px 30px rgba(0,0,0,0.45)',
          transform: `rotate(${tilt}deg) scale(${p})`,
        }}
      >
        {text}
      </div>
    </AbsoluteFill>
  );
};

/**
 * The end card: what to do, large, on a solid background. It is its own segment after the
 * last shot, so nothing else (footage, captions, fact cards, labels) is ever under it.
 */
const EndCard: React.FC<{text: string; sub?: string; accent: string}> = ({text, sub, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = spring({frame, fps, durationInFrames: 12, config: {damping: 13}});
  return (
    <AbsoluteFill style={{backgroundColor: '#111111'}}>
      <AbsoluteFill style={{justifyContent: 'center', alignItems: 'center', paddingLeft: SAFE.left, paddingRight: SAFE.right - 40, paddingBottom: 260}}>
        <div style={{fontFamily: FONT, fontWeight: 800, fontSize: fitFont(parseLine(text), TEXT_BOXES.cta.px, TEXT_BOXES.cta.width, TEXT_BOXES.cta.lines), lineHeight: 1.05, textAlign: 'center', color: 'white', ...BALANCE, transform: `scale(${interpolate(p, [0, 1], [0.6, 1])})`}}>
          <Words words={parseLine(text)} accent={accent} />
        </div>
        {sub ? (
          <div style={{marginTop: 40, fontFamily: FONT, fontWeight: 800, fontSize: fitFont(parseLine(sub), TEXT_BOXES.sub.px, TEXT_BOXES.sub.width, TEXT_BOXES.sub.lines, 40), maxWidth: TEXT_BOXES.sub.width + 60, textAlign: 'center', lineHeight: 1.15, ...BALANCE, color: '#1A1A1A', backgroundColor: accent, padding: '16px 30px', borderRadius: 18, opacity: interpolate(frame, [6, 14], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.quad)})}}>
            {sub}
          </div>
        ) : null}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** Test mode only ("guide": true in reel.json): which shot and clip time is on screen. */
const GuideLabel: React.FC<{shot: number; clip: string; from: number}> = ({shot, clip, from}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{paddingTop: LAYOUT.guide.top, paddingLeft: SAFE.left}}>
      <div style={{alignSelf: 'flex-start', fontFamily: FONT, fontWeight: 800, fontSize: 40, color: '#00E5FF', backgroundColor: 'rgba(0,0,0,0.7)', padding: '10px 18px', borderRadius: 10}}>
        {`TEST: shot ${shot}, ${clip} at ${(from + frame / fps).toFixed(1)} s`}
      </div>
    </AbsoluteFill>
  );
};

export const Reel: React.FC<ReelProps> = (props) => {
  const {fps} = useVideoConfig();
  const accent = props.accent || YELLOW;
  const {shots, totalFrames, ctaStart} = buildTimeline(props, fps);
  return (
    <AbsoluteFill style={{backgroundColor: 'black', color: 'white'}}>
      {shots.map((s) => (
        <Sequence key={`clip${s.index}`} from={s.startFrame} durationInFrames={s.frames} name={`Clip ${s.index + 1}`}>
          <MovingClip shot={s} frames={s.frames} />
        </Sequence>
      ))}
      <Sequence from={ctaStart} durationInFrames={totalFrames - ctaStart} name="End card">
        <EndCard text={props.cta.text} sub={props.cta.sub} accent={accent} />
      </Sequence>
      {shots.map((s) => {
        const seconds = s.frames / fps;
        const words = wordTimings(s, props.transcripts?.[s.clip] ?? null) as Word[];
        return (
          <Sequence key={`text${s.index}`} from={s.startFrame} durationInFrames={s.frames} name={`Words ${s.index + 1}`}>
            {s.index === 0 ? <Hook line={s.line} accent={accent} /> : <Captions words={words} seconds={seconds} accent={accent} />}
            {(s.facts || []).slice(0, 2).map((f: string, i: number) => (
              <Sequence key={i} from={Math.round(factAt(i) * fps)} name={`Fact ${i + 1}`}>
                <FactCard text={f} index={i} />
              </Sequence>
            ))}
            {props.guide ? <GuideLabel shot={s.index + 1} clip={s.clip} from={s.from} /> : null}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
