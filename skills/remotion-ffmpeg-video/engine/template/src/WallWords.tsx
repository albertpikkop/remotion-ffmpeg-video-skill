import React from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  OffthreadVideo,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import {clipSrc} from './clips';
import type {HeadlinePage, HeadlinePanelSpec, KnockSwap, Paint, PanelLogo, PanelTag, PlacedItem, PlacedText, PlacedWord, ShotSpec, ShotSwap} from './types';

const TEXT_FONT = 'InterReelBlack';
const NOTE_FONT = 'InterReel';

const APPEAR_FRAMES = 3; // a word takes this long to come up
const HEAD_START = 1; // and it begins one frame before he says it
const KNOCK_FRAMES = 20; // the old word is gone this long after it was hit
const PUSHED_FRAMES = 11; // and this long after his hand took it along
const LAND_FRAMES = 5; // the new word drops onto its place in this long
const SMALL = 0.46; // size of the new word while it sits in his hand
const SETTLE_FRAMES = 6; // a letter that lands comes to rest in this long
const SHAKE_FRAMES = 6;
const TICK_FRAMES = 5;

let fontsAsked = false;
const loadWallFonts = () => {
  if (fontsAsked || typeof document === 'undefined') return;
  fontsAsked = true;
  const handle = delayRender('wall font');
  new FontFace(TEXT_FONT, `url(${staticFile('fonts/Inter-Black.ttf')}) format('truetype')`).load().then((face) => {
    document.fonts.add(face);
    continueRender(handle);
  });
};

const ramp = (frame: number, start: number, length: number): number =>
  interpolate(frame, [start, start + length], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)});

const share = (frame: number, from: number, to: number): number => Math.max(0, Math.min(1, (frame - from) / Math.max(1, to - from)));

type LettersProps = {text: string; x: number; y: number; size: number; paint: Paint; panel: HeadlinePanelSpec; opacity?: number};

/** Letters with their outline behind them. Their size and tracking are the ones the words were measured with. */
const Letters: React.FC<LettersProps> = ({text, x, y, size, paint, panel, opacity = 1}) => (
  <text
    x={x}
    y={y}
    fontFamily={TEXT_FONT}
    fontSize={size}
    fill={paint.fill}
    stroke={paint.edge ?? 'none'}
    strokeWidth={paint.edge ? size * panel.edge * 2 : 0}
    strokeLinejoin="round"
    opacity={opacity}
    style={{paintOrder: 'stroke', letterSpacing: `${panel.tracking}em`, fontKerning: 'none', fontVariantLigatures: 'none'}}
  >
    {text}
  </text>
);

/** A small line: the place, the source. */
const SmallText: React.FC<{text: PlacedText & Paint; panel: HeadlinePanelSpec; opacity: number}> = ({text, panel, opacity}) => (
  <text
    x={text.x}
    y={text.y}
    fontFamily={NOTE_FONT}
    fontWeight={700}
    fontSize={text.size}
    fill={text.fill}
    stroke={text.edge ?? 'none'}
    strokeWidth={text.edge ? text.size * panel.noteEdge * 2 : 0}
    strokeLinejoin="round"
    opacity={opacity}
    style={{paintOrder: 'stroke'}}
  >
    {text.text}
  </text>
);

/** How far a word has come up. A word timed at 0 is there in the very first picture: that picture is also the cover. */
const shown = (frame: number, litFrame: number): number => (litFrame <= 0 ? 1 : ramp(frame, litFrame - HEAD_START, APPEAR_FRAMES));

const Word: React.FC<{word: PlacedWord; panel: HeadlinePanelSpec}> = ({word, panel}) => {
  const p = shown(useCurrentFrame(), word.litFrame);
  if (p <= 0) return null;
  const {x, y} = word;
  const cy = y - word.size * 0.36;
  const grown = 0.86 + 0.14 * p;
  return (
    <g transform={p < 1 ? `translate(${x} ${cy}) scale(${grown.toFixed(3)}) translate(${-x} ${-cy})` : undefined}>
      <Letters text={word.text} x={x} y={y} size={word.size} paint={word} panel={panel} opacity={Math.min(1, p * 1.5)} />
    </g>
  );
};

/** One line of a stack: the word, the little box before it (if the list has boxes) and later the tick in that place. */
const Item: React.FC<{item: PlacedItem; panel: HeadlinePanelSpec}> = ({item, panel}) => {
  const frame = useCurrentFrame();
  const p = shown(frame, item.litFrame);
  if (p <= 0) return null;
  if (!item.marker) return <Word word={item} panel={panel} />;
  const {x, y, side} = item.marker;
  const line = side * 0.13;
  const box = {x: x + line / 2, y: y + line / 2, width: side - line, height: side - line, rx: side * 0.2, fill: 'none'};
  const drawn = item.tickFrame === undefined ? 0 : ramp(frame, item.tickFrame, TICK_FRAMES);
  const pressed = item.tickFrame === undefined ? 1 : 1 + 0.16 * (drawn > 0 ? 1 - ramp(frame, item.tickFrame, TICK_FRAMES + 5) : 0);
  const tick = `M${x + side * 0.16} ${y + side * 0.5} L${x + side * 0.43} ${y + side * 0.78} L${x + side * 1.02} ${y + side * 0.04}`;
  const dash = {strokeDasharray: 2 * side, strokeDashoffset: 2 * side * (1 - drawn), strokeLinecap: 'round', strokeLinejoin: 'round', fill: 'none'} as const;
  const [cx, cy] = [x + side / 2, y + side / 2];
  return (
    <g>
      {item.marker.boxed ? (
        <g opacity={Math.min(1, p * 1.5)}>
          {item.edge ? <rect {...box} stroke={item.edge} strokeWidth={line * 2.1} /> : null}
          <rect {...box} stroke={item.fill} strokeWidth={line} />
        </g>
      ) : null}
      <Word word={item} panel={panel} />
      {drawn > 0 ? (
        <g transform={`translate(${cx} ${cy}) scale(${pressed.toFixed(3)}) translate(${-cx} ${-cy})`}>
          <path d={tick} {...dash} stroke={item.tickEdge} strokeWidth={side * 0.42} />
          <path d={tick} {...dash} stroke={item.tickFill} strokeWidth={side * 0.24} />
        </g>
      ) : null}
    </g>
  );
};

const handAt = (hand: ShotSwap['hand'], frame: number): [number, number] => {
  if (hand.length === 1) return [hand[0][1], hand[0][2]];
  const frames = hand.map((h) => h[0]);
  const held = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
  return [interpolate(frame, frames, hand.map((h) => h[1]), held), interpolate(frame, frames, hand.map((h) => h[2]), held)];
};

/** The words tremble when something hits them. */
const shakeAt = (hits: [number, number][], frame: number): number =>
  hits.reduce((sum, [hit, size]) => {
    const n = frame - hit;
    return n >= 0 && n < SHAKE_FRAMES ? sum + size * (1 - n / SHAKE_FRAMES) * (n % 2 ? -1 : 1) : sum;
  }, 0);

/** Short strokes around the spot that was hit. */
const Burst: React.FC<{x: number; y: number; size: number; paint: Paint; since: number}> = ({x, y, size, paint, since}) => {
  if (since < 0 || since > 5) return null;
  const near = size * (0.62 + 0.16 * since);
  const far = near + size * 0.42 * (1 - since / 6);
  const strokes = Array.from({length: 10}, (_, i) => (i / 10) * Math.PI * 2 + 0.3).map((a, i) => (
    <line key={i} x1={x + Math.cos(a) * near * 1.7} y1={y + Math.sin(a) * near} x2={x + Math.cos(a) * far * 1.7} y2={y + Math.sin(a) * far} />
  ));
  return (
    <g strokeLinecap="round" opacity={1 - since / 6}>
      {paint.edge ? (
        <g stroke={paint.edge} strokeWidth={18}>
          {strokes}
        </g>
      ) : null}
      <g stroke={paint.fill} strokeWidth={9}>
        {strokes}
      </g>
    </g>
  );
};

/** The last word is shot off its line and falls; the new one flies in from his hand, letter by letter. */
const Shot: React.FC<{swap: ShotSwap; old: PlacedWord; panel: HeadlinePanelSpec}> = ({swap, old, panel}) => {
  const frame = useCurrentFrame();
  const middle = swap.y - swap.size * 0.36;
  const [sx, sy] = handAt(swap.hand, swap.outFrame);
  const ox = old.x + swap.oldWidth / 2;
  const gone = share(frame, swap.hitFrame, swap.hitFrame + KNOCK_FRAMES);
  const side = sx > ox ? -1 : 1; // it is knocked away from the hand that shot it
  const px = ox + side * 150 * gone;
  const py = middle - 60 * gone + 900 * gone * gone;
  const shot = share(frame, swap.outFrame, swap.hitFrame);
  const tail = Math.max(0, shot - 0.34);
  const landed = swap.letters.every((letter) => frame >= letter.to + SETTLE_FRAMES);
  const wx = swap.x + swap.width / 2;
  const pellet = {x1: sx + (ox - sx) * tail, y1: sy + (middle - sy) * tail, x2: sx + (ox - sx) * shot, y2: sy + (middle - sy) * shot};
  return (
    <g>
      {gone < 1 ? (
        <g transform={`translate(${px.toFixed(1)} ${py.toFixed(1)}) rotate(${(side * 70 * gone).toFixed(1)})`} opacity={1 - gone ** 5}>
          <Letters text={old.text} x={-swap.oldWidth / 2} y={swap.size * 0.36} size={swap.size} paint={old} panel={panel} />
        </g>
      ) : null}
      {frame >= swap.outFrame && frame < swap.hitFrame ? (
        <g strokeLinecap="round">
          <line {...pellet} stroke="#0B0D10" strokeWidth={22} opacity={0.7} />
          <line {...pellet} stroke={swap.shot.edge ? swap.shot.fill : '#FFFFFF'} strokeWidth={11} />
          <circle cx={pellet.x2} cy={pellet.y2} r={17} fill="#0B0D10" />
        </g>
      ) : null}
      <Burst x={ox} y={middle} size={swap.size} paint={swap.shot} since={frame - swap.hitFrame} />
      {landed ? (
        <Letters text={swap.text} x={swap.x} y={swap.y} size={swap.size} paint={swap} panel={panel} />
      ) : (
        swap.letters.map((letter, i) => {
          if (frame < swap.loadFrame) return null;
          const half = (i + 1 < swap.letters.length ? swap.letters[i + 1].x : swap.x + swap.width) - letter.x;
          const [hx, hy] = handAt(swap.hand, Math.min(frame, letter.from));
          const cx = letter.x + half / 2;
          const p = share(frame, letter.from, letter.to);
          const q = Math.sin((p * Math.PI) / 2);
          const x = hx + (cx - wx) * SMALL + (cx - hx - (cx - wx) * SMALL) * q;
          const y = hy + (middle - hy) * q;
          const grown = ramp(frame, swap.loadFrame, 4) * (SMALL + (1 - SMALL) * q);
          const settle = p >= 1 ? 1 + 0.26 * (1 - ramp(frame, letter.to, SETTLE_FRAMES)) : 1;
          const turn = p > 0 ? (1 - p) * (i % 2 ? 26 : -26) : 0;
          return (
            <g key={i} transform={`translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${turn.toFixed(1)}) scale(${(grown * settle).toFixed(3)})`}>
              <Letters text={letter.text} x={-half / 2} y={swap.size * 0.36} size={swap.size} paint={swap} panel={panel} />
            </g>
          );
        })
      )}
    </g>
  );
};

/** His hand takes the last word along, as fast as it moves itself; the new one drops into the free place. */
const Knock: React.FC<{swap: KnockSwap; old: PlacedWord; panel: HeadlinePanelSpec}> = ({swap, old, panel}) => {
  const frame = useCurrentFrame();
  const middle = swap.y - swap.size * 0.36;
  const gone = share(frame, swap.hitFrame, swap.hitFrame + PUSHED_FRAMES);
  const way = 1 - (1 - gone) ** 2;
  const x = old.x + swap.oldWidth / 2 + swap.push[0] * way;
  const y = middle + swap.push[1] * way + 160 * gone * gone;
  const turn = (swap.push[0] < 0 ? -1 : 1) * 30 * way;
  const wx = swap.x + swap.width / 2;
  const down = ramp(frame, swap.landFrame, LAND_FRAMES);
  return (
    <g>
      {gone < 1 ? (
        <g transform={`translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${turn.toFixed(1)})`} opacity={1 - gone ** 4}>
          <Letters text={old.text} x={-swap.oldWidth / 2} y={swap.size * 0.36} size={swap.size} paint={old} panel={panel} />
        </g>
      ) : null}
      {frame >= swap.landFrame ? (
        <g transform={`translate(${wx} ${middle}) scale(${(1.55 - 0.55 * down).toFixed(3)}) translate(${-wx} ${-middle})`} opacity={Math.min(1, 0.4 + down)}>
          <Letters text={swap.text} x={swap.x} y={swap.y} size={swap.size} paint={swap} panel={panel} />
        </g>
      ) : null}
    </g>
  );
};

/** What makes the line tremble, and how much. */
const hitsOf = (swap: KnockSwap | ShotSwap): [number, number][] =>
  swap.how === 'knock'
    ? [[swap.hitFrame, 6], [swap.landFrame + LAND_FRAMES - 1, 9]]
    : [[swap.hitFrame, 11], ...swap.letters.map((letter): [number, number] => [letter.to, 5])];

const PhraseWords: React.FC<{page: HeadlinePage; panel: HeadlinePanelSpec}> = ({page, panel}) => {
  const frame = useCurrentFrame();
  const {words = [], swap} = page;
  const shake = swap ? shakeAt(hitsOf(swap), frame) : 0;
  const old = words[words.length - 1];
  return (
    <g transform={`translate(${shake.toFixed(2)} 0)`}>
      {(swap ? words.slice(0, -1) : words).map((w, i) => (
        <Word key={i} word={w} panel={panel} />
      ))}
      {swap?.how === 'knock' ? <Knock swap={swap} old={old} panel={panel} /> : null}
      {swap?.how === 'shot' ? <Shot swap={swap} old={old} panel={panel} /> : null}
    </g>
  );
};

const PageText: React.FC<{page: HeadlinePage; panel: HeadlinePanelSpec; first: boolean; fps: number}> = ({page, panel, first, fps}) => {
  const frame = useCurrentFrame();
  return (
    <g>
      <PhraseWords page={page} panel={panel} />
      {(page.items ?? []).map((item, i) => (
        <Item key={i} item={item} panel={panel} />
      ))}
      {page.note ? <SmallText text={page.note} panel={panel} opacity={first ? 1 : ramp(frame, Math.round(page.t0 * fps), 4)} /> : null}
    </g>
  );
};

type PictureProps = {shot: ShotSpec; spineFile: string; fps: number; width: number; height: number};

/** The footage as it was filmed, from edge to edge. A shot may be shown a little larger; nothing is laid over it. */
const Picture: React.FC<PictureProps> = ({shot, spineFile, fps, width, height}) => {
  const frame = useCurrentFrame();
  const startF = Math.round(shot.t0 * fps);
  const dur = Math.max(1, Math.round(shot.t1 * fps) - startF);
  const scene = shot.kind === 'broll_full';
  const from = (scene ? shot.zoomFrom : shot.scaleFrom) ?? 1;
  const to = (scene ? shot.zoomTo : shot.scaleTo) ?? from;
  const zoom = from + (to - from) * share(frame, startF, startF + dur);
  const video = <OffthreadVideo src={scene ? clipSrc(shot.clip) : staticFile(spineFile)} muted style={{width, height}} />;
  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: shot.brollShiftY ?? 0,
          width,
          height,
          transform: zoom === 1 ? undefined : `scale(${zoom})`,
          transformOrigin: shot.origin ?? '50% 40%',
        }}
      >
        {scene ? (
          <Sequence from={startF} durationInFrames={dur} layout="none">
            {video}
          </Sequence>
        ) : (
          video
        )}
      </div>
    </AbsoluteFill>
  );
};

const Logo: React.FC<{logo: PanelLogo; ink: 'light' | 'dark'}> = ({logo, ink}) => (
  <Img
    src={staticFile(ink === 'dark' ? logo.dark : logo.light)}
    style={{
      position: 'absolute',
      left: logo.x,
      top: logo.y,
      width: logo.w,
      height: logo.h,
      objectFit: 'contain',
      objectPosition: 'left top',
      filter: ink === 'dark' ? undefined : 'drop-shadow(0 0 2px rgba(11,13,16,0.95)) drop-shadow(0 1px 7px rgba(11,13,16,0.75))',
    }}
  />
);

/** The offer and the place, level with the logo. It may change with time, or step aside while the large words say the same. */
const Tag: React.FC<{tag: PanelTag; ink: 'light' | 'dark'; panel: HeadlinePanelSpec}> = ({tag, ink, panel}) => {
  const frame = useCurrentFrame();
  const paint = tag.paint[ink];
  const part = tag.parts.find(({from, to}) => frame >= from && frame < to);
  if (!part) return null;
  return (
    <text
      x={tag.x}
      y={tag.y}
      textAnchor="end"
      fontFamily={NOTE_FONT}
      fontWeight={700}
      fontSize={tag.size}
      stroke={paint.text.edge ?? 'none'}
      strokeWidth={paint.text.edge ? tag.size * panel.noteEdge * 2 : 0}
      strokeLinejoin="round"
      style={{paintOrder: 'stroke'}}
    >
      {part.text.split('==').map((piece, i) => (
        <tspan key={i} fill={i % 2 ? paint.key.fill : paint.text.fill}>
          {piece}
        </tspan>
      ))}
    </text>
  );
};

const pageAt = (pages: HeadlinePage[], frame: number, fps: number): number => {
  for (let i = pages.length - 1; i >= 0; i--) {
    if (frame >= Math.round(pages[i].t0 * fps)) return i;
  }
  return 0;
};

/** The picture and, straight on it, the words he is saying, the logo and the offer. */
export const WallLayout: React.FC<PictureProps & {panel: HeadlinePanelSpec}> = ({panel, ...picture}) => {
  loadWallFonts();
  const {shot, fps, width, height} = picture;
  const frame = useCurrentFrame();
  const index = pageAt(panel.pages, frame, fps);
  const page = panel.pages[index];
  const ink = shot.logoInk ?? 'light';
  return (
    <AbsoluteFill>
      <Picture {...picture} />
      {panel.logo && ink !== 'none' ? <Logo logo={panel.logo} ink={ink} /> : null}
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{position: 'absolute', inset: 0}}>
        {panel.tag && ink !== 'none' ? <Tag tag={panel.tag} ink={ink} panel={panel} /> : null}
        {frame < Math.round(page.t1 * fps) ? <PageText page={page} panel={panel} first={index === 0} fps={fps} /> : null}
      </svg>
    </AbsoluteFill>
  );
};
