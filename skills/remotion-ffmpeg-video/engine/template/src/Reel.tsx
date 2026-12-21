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
  spring,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import type {
  BrandLogoSpec,
  CaptionSpec,
  EndCtaSpec,
  FactCardSpec,
  MemoryPointsSpec,
  ReelProps,
  ShotSpec,
} from './types';

const FONT = 'InterReel';
const EDIT_GRADE = 'contrast(1.06) saturate(1.12) brightness(1.02)';

let fontLoaded = false;
const loadFont = () => {
  if (fontLoaded || typeof document === 'undefined') return;
  fontLoaded = true;
  const h = delayRender('font');
  const faces = [
    new FontFace(FONT, `url(${staticFile('fonts/Inter-Bold.ttf')}) format('truetype')`, {weight: '700'}),
    new FontFace(FONT, `url(${staticFile('fonts/Inter-ExtraBold.ttf')}) format('truetype')`, {weight: '800'}),
    new FontFace(FONT, `url(${staticFile('fonts/Inter-Black.ttf')}) format('truetype')`, {weight: '900'}),
  ];
  Promise.all(faces.map((x) => x.load())).then((fs) => {
    fs.forEach((x) => document.fonts.add(x));
    continueRender(h);
  });
};

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

const faceAt = (keys: [number, number, number][], sec: number, w: number, h: number): [number, number] => {
  if (!keys || keys.length === 0) return [w * 0.5, h * 0.44];
  if (sec <= keys[0][0]) return [keys[0][1], keys[0][2]];
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, x0, y0] = keys[i];
    const [t1, x1, y1] = keys[i + 1];
    if (sec >= t0 && sec <= t1) {
      const a = t1 === t0 ? 0 : (sec - t0) / (t1 - t0);
      return [x0 + (x1 - x0) * a, y0 + (y1 - y0) * a];
    }
  }
  const last = keys[keys.length - 1];
  return [last[1], last[2]];
};

// Parse ==marked== spans OR explicit highlight phrases into styled runs
const splitMarked = (text: string, highlights?: string[]): {s: string; hi: boolean}[] => {
  if (text.includes('==')) {
    const parts = text.split(/(==.+?==)/g);
    const out: {s: string; hi: boolean}[] = [];
    for (const part of parts) {
      if (!part) continue;
      if (part.startsWith('==') && part.endsWith('==') && part.length > 4) {
        out.push({s: part.slice(2, -2), hi: true});
      } else {
        out.push({s: part, hi: false});
      }
    }
    return out;
  }
  const his = highlights ?? [];
  if (!his.length) return [{s: text, hi: false}];
  const runs: {s: string; hi: boolean}[] = [];
  let rest = text;
  while (rest.length) {
    let best = -1;
    let bw = '';
    for (const h of his) {
      if (!h) continue;
      const idx = rest.toLowerCase().indexOf(h.toLowerCase());
      if (idx >= 0 && (best < 0 || idx < best)) {
        best = idx;
        bw = rest.slice(idx, idx + h.length);
      }
    }
    if (best < 0) {
      runs.push({s: rest, hi: false});
      break;
    }
    if (best > 0) runs.push({s: rest.slice(0, best), hi: false});
    runs.push({s: bw, hi: true});
    rest = rest.slice(best + bw.length);
  }
  return runs;
};

const clipSrc = (clip?: string) => {
  if (!clip) return '';
  if (clip.startsWith('clips/')) return staticFile(clip);
  return staticFile(clip.endsWith('.mp4') ? `clips/${clip}` : `clips/${clip}.mp4`);
};

// Raw vs Edited wipe x-position over normalized shot progress (0..1)
const WIPE_KEYS: [number, number][] = [
  [0.0, 1080],
  [0.18, 1080],
  [0.42, 540],
  [0.72, 540],
  [0.95, 0],
];

const wipeXAt = (localSec: number, durSec: number, width: number): number => {
  const norm = durSec > 0 ? clamp(localSec / durSec, 0, 1) : 1;
  for (let i = 0; i < WIPE_KEYS.length - 1; i++) {
    const [a, xa] = WIPE_KEYS[i];
    const [b, xb] = WIPE_KEYS[i + 1];
    if (norm <= b) {
      const x1080 = interpolate(norm, [a, b], [xa, xb], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
        easing: Easing.inOut(Easing.cubic),
      });
      return (x1080 / 1080) * width;
    }
  }
  return 0;
};

export const Reel: React.FC<ReelProps> = (props) => {
  loadFont();

  const {
    fps,
    width,
    height,
    spineFile,
    overlayMode = 'standard',
    brandLogo,
    memoryPoints,
    captionY,
    captionScale = 1.0,
    captionStyle = 'pill',
    captionEmphasisScale = 1.0,
    captionAnimation = 'pop',
    captionWeight = 900,
    captionRightMargin = 40,
    faceTrack,
    shots,
    factCards,
    captions,
    endCta,
    theme,
  } = props;

  const isCleanTalkingHead = overlayMode === 'clean_talking_head';
  const hasTopBand = Boolean(
    memoryPoints && memoryPoints.enabled && (memoryPoints.layout ?? 'top_band') === 'top_band',
  );
  const topBandH = hasTopBand ? (memoryPoints?.bandHeight ?? 468) : 0;
  const topBandShiftY = hasTopBand ? (memoryPoints?.videoShiftY ?? 280) : 0;

  const HI = theme?.highlight ?? '#ffe56b';
  const INK = theme?.ink ?? '#18181b';
  const PAPER = theme?.paper ?? '#f6f2e9';
  const MUTED = theme?.muted ?? '#524e46';
  const DARK = theme?.dark ?? '#0e1014';
  const CAP_COLOR = theme?.captionColor ?? '#ffffff';

  const frame = useCurrentFrame();
  const t = frame / fps;
  const f = (sec: number) => Math.round(sec * fps);

  const isEndCardActive = Boolean(
    endCta && endCta.enabled && endCta.mode === 'end_card' && frame >= f(endCta.start_s),
  );

  const pop = (startFrame: number, dur = 7) =>
    spring({
      frame: Math.max(0, frame - startFrame),
      fps,
      config: {damping: 16, stiffness: 220, mass: 0.7},
      durationInFrames: dur,
    });

  const activeShot = (): ShotSpec => {
    for (let i = shots.length - 1; i >= 0; i--) {
      if (t >= shots[i].t0 - 1e-4) return shots[i];
    }
    return shots[0];
  };

  const shot = activeShot();

  const renderMarked = (text: string, highlights?: string[]) =>
    splitMarked(text, highlights).map((r, i) =>
      r.hi ? (
        <span key={i} style={{background: HI, color: INK, padding: '2px 14px', borderRadius: 12}}>
          {r.s}
        </span>
      ) : (
        <React.Fragment key={i}>{r.s}</React.Fragment>
      ),
    );

  // 1. Speaker full-screen layer (talking / end_hold / base for reverse PiP & wipe)
  const renderSpeakerFull = (sShot: ShotSpec, grade?: string) => {
    const startF = f(sShot.t0);
    const dur = Math.max(1, f(sShot.t1) - startF);
    const prog = clamp((frame - startF) / dur, 0, 1);
    const s0 = sShot.scaleFrom ?? (isCleanTalkingHead ? 1.0 : 1.24);
    const s1 = sShot.scaleTo ?? s0;
    const s = s0 + (s1 - s0) * prog;
    const [fx, fy] = faceAt(faceTrack, t, width, height);
    const tx = clamp((sShot.panX ?? width * 0.5) - fx * s, width - width * s, 0);
    const baseTy = clamp((sShot.panY ?? 780) - fy * s, height - height * s, 0);

    if (hasTopBand) {
      const viewH = Math.max(1, height - topBandH);
      // Position footage cleanly inside the viewport below the top band without cropping face/head
      const localTy = clamp(baseTy + topBandShiftY - topBandH, viewH - height * s, 0);
      return (
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: topBandH,
            width,
            height: viewH,
            overflow: 'hidden',
            background: DARK,
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: tx,
              top: localTy,
              width,
              height,
              transform: `scale(${s})`,
              transformOrigin: '0 0',
              filter: grade,
            }}
          >
            <OffthreadVideo src={staticFile(spineFile)} muted style={{width, height}} />
          </div>
        </div>
      );
    }

    return (
      <AbsoluteFill style={{overflow: 'hidden', background: DARK}}>
        <div
          style={{
            position: 'absolute',
            left: tx,
            top: baseTy,
            width,
            height,
            transform: `scale(${s})`,
            transformOrigin: '0 0',
            filter: grade,
          }}
        >
          <OffthreadVideo src={staticFile(spineFile)} muted style={{width, height}} />
        </div>
      </AbsoluteFill>
    );
  };

  // 2. Full-screen running B-roll + Speaker PiP
  const renderBrollWithSpeakerPip = (sShot: ShotSpec) => {
    const startF = f(sShot.t0);
    const localF = frame - startF;
    const dur = Math.max(1, f(sShot.t1) - startF);
    const z = interpolate(localF, [0, dur], [sShot.zoomFrom ?? 1.04, sShot.zoomTo ?? 1.12], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    const pIn = pop(startF + 2, 8);
    const pOut = sShot.hidePipAt
      ? interpolate(t, [sShot.hidePipAt - 0.22, sShot.hidePipAt], [1, 0], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        })
      : 1;
    const p = Math.min(pIn, pOut);

    const pw = 350;
    const ph = 460;
    const [fx, fy] = faceAt(faceTrack, t, width, height);
    const k = sShot.pipScale ?? 1.16;
    const left = clamp(pw / 2 - fx * k, pw - width * k, 0);
    const top = clamp(ph * 0.36 - fy * k, ph - height * k, 0);
    const sideStyle = sShot.pipSide === 'left' ? {left: 38} : {right: 38};
    const originSide = sShot.pipSide === 'left' ? 'left center' : 'right center';

    return (
      <AbsoluteFill style={{background: DARK, overflow: 'hidden'}}>
        <Sequence from={startF} durationInFrames={dur} layout="none">
          <AbsoluteFill
            style={{
              transform: `translateY(${sShot.brollShiftY ?? 0}px) scale(${z})`,
              transformOrigin: sShot.origin ?? '50% 50%',
            }}
          >
            <OffthreadVideo src={clipSrc(sShot.clip)} muted style={{width, height}} />
          </AbsoluteFill>
        </Sequence>
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            height: 760,
            background:
              'linear-gradient(to top, rgba(10,12,16,0.68) 0%, rgba(10,12,16,0.22) 55%, rgba(10,12,16,0) 100%)',
          }}
        />
        {p > 0.01 ? (
          <div
            style={{
              position: 'absolute',
              ...sideStyle,
              top: sShot.pipTop ?? 520,
              width: pw,
              height: ph,
              borderRadius: 34,
              overflow: 'hidden',
              border: '6px solid #ffffff',
              boxShadow: '0 18px 44px rgba(0,0,0,0.52)',
              transform: `scale(${0.75 + 0.25 * p})`,
              transformOrigin: originSide,
              opacity: p,
              background: DARK,
            }}
          >
            <div
              style={{
                position: 'absolute',
                width,
                height,
                left,
                top,
                transform: `scale(${k})`,
                transformOrigin: '0 0',
              }}
            >
              <OffthreadVideo src={staticFile(spineFile)} muted style={{width, height}} />
            </div>
          </div>
        ) : null}
      </AbsoluteFill>
    );
  };

  // 3. Reverse PiP: Running B-roll window over full-frame Speaker
  const renderBrollPipWindow = (sShot: ShotSpec) => {
    const startF = f(sShot.t0);
    const localF = frame - startF;
    const dur = Math.max(1, f(sShot.t1) - startF);
    const p = pop(startF + 2, 8);
    const z = interpolate(localF, [0, dur], [sShot.zoomFrom ?? 1.02, sShot.zoomTo ?? 1.1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    const pw = 355;
    const ph = 485;
    const sideStyle = sShot.pipSide === 'left' ? {left: 36} : {right: 36};
    const originSide = sShot.pipSide === 'left' ? 'left center' : 'right center';

    return (
      <div
        style={{
          position: 'absolute',
          ...sideStyle,
          top: sShot.pipTop ?? 515,
          width: pw,
          height: ph,
          borderRadius: 34,
          overflow: 'hidden',
          border: '6px solid #ffffff',
          boxShadow: '0 18px 44px rgba(0,0,0,0.48)',
          transform: `scale(${0.75 + 0.25 * p})`,
          transformOrigin: originSide,
          opacity: p,
          background: DARK,
        }}
      >
        <Sequence from={startF} durationInFrames={dur} layout="none">
          <OffthreadVideo
            src={clipSrc(sShot.clip)}
            muted
            style={{
              position: 'absolute',
              top: -(pw * (height / width) - ph) / 2,
              left: 0,
              width: pw,
              height: pw * (height / width),
              transform: `scale(${z})`,
              transformOrigin: sShot.origin ?? '50% 50%',
            }}
          />
        </Sequence>
      </div>
    );
  };

  // 4. Full-screen running B-roll (no PiP)
  const renderBrollFull = (sShot: ShotSpec) => {
    const startF = f(sShot.t0);
    const localF = frame - startF;
    const dur = Math.max(1, f(sShot.t1) - startF);
    const z = interpolate(localF, [0, dur], [sShot.zoomFrom ?? 1.04, sShot.zoomTo ?? 1.12], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    return (
      <AbsoluteFill style={{background: DARK, overflow: 'hidden'}}>
        <Sequence from={startF} durationInFrames={dur} layout="none">
          <AbsoluteFill
            style={{
              transform: `translateY(${sShot.brollShiftY ?? 0}px) scale(${z})`,
              transformOrigin: sShot.origin ?? '50% 50%',
            }}
          >
            <OffthreadVideo src={clipSrc(sShot.clip)} muted style={{width, height}} />
          </AbsoluteFill>
        </Sequence>
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            height: 760,
            background:
              'linear-gradient(to top, rgba(10,12,16,0.68) 0%, rgba(10,12,16,0.22) 55%, rgba(10,12,16,0) 100%)',
          }}
        />
        {(sShot.topScrim ?? 0) > 0 ? (
          <div
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              top: 0,
              height: 520,
              background: `linear-gradient(to bottom, rgba(10,12,16,${sShot.topScrim}) 0%, rgba(10,12,16,${(sShot.topScrim ?? 0) * 0.55}) 58%, rgba(10,12,16,0) 100%)`,
              pointerEvents: 'none',
            }}
          />
        ) : null}
      </AbsoluteFill>
    );
  };

  // 5. 3-Box Running-Video Cinematic Letterbox (zero black/blank/blur boxes!)
  const renderLetterbox3Box = (sShot: ShotSpec) => {
    const LB_TOP = 470;
    const LB_H = 540;
    const LB_EDGE = 6;
    const TOPBOX_H = LB_TOP - 8;
    const BOTBOX_Y = LB_TOP + LB_H + 8;

    const startF = f(sShot.t0);
    const localF = frame - startF;
    const dur = Math.max(1, f(sShot.t1) - startF);
    const e = interpolate(localF, [0, 9], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
      easing: Easing.inOut(Easing.cubic),
    });
    const z = interpolate(localF, [0, dur], [sShot.zoomFrom ?? 1.02, sShot.zoomTo ?? 1.1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });

    const [fx, fy] = faceAt(faceTrack, t, width, height);
    const topScale = sShot.topScale ?? 1.26;
    const topLeft = clamp(width * 0.5 - fx * topScale, width - width * topScale, 0);
    const topTop = clamp((sShot.topEyeY ?? 285) - fy * topScale, TOPBOX_H - height * topScale, 0);

    const topBoxY = -(TOPBOX_H + LB_EDGE) * (1 - e);
    const botBoxY = BOTBOX_Y + (height - BOTBOX_Y + LB_EDGE) * (1 - e);

    return (
      <AbsoluteFill style={{background: DARK, overflow: 'hidden'}}>
        {/* Middle 2:1 running video behind sliding top & bottom boxes -> 0 dark frames during slide-in */}
        <Sequence from={startF} durationInFrames={dur} layout="none">
          <AbsoluteFill style={{overflow: 'hidden'}}>
            <div
              style={{
                position: 'absolute',
                left: 0,
                top: sShot.midShiftY ?? -90,
                width,
                height,
                transform: `scale(${z * 1.08})`,
                transformOrigin: '50% 42%',
              }}
            >
              <OffthreadVideo src={clipSrc(sShot.clip)} muted style={{width, height}} />
            </div>
          </AbsoluteFill>
        </Sequence>

        {/* Crisp dark seams */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: topBoxY + TOPBOX_H,
            width,
            height: LB_TOP - TOPBOX_H,
            background: DARK,
            opacity: e,
          }}
        />
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: LB_TOP + LB_H,
            width,
            height: BOTBOX_Y - LB_TOP - LB_H,
            background: DARK,
            opacity: e,
          }}
        />

        {/* Top running-video box: speaker in sync */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: topBoxY,
            width,
            height: TOPBOX_H,
            overflow: 'hidden',
            borderBottom: `${LB_EDGE}px solid #ffffff`,
            boxSizing: 'border-box',
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: topLeft,
              top: topTop,
              width,
              height,
              transform: `scale(${topScale})`,
              transformOrigin: '0 0',
            }}
          >
            <OffthreadVideo src={staticFile(spineFile)} muted style={{width, height}} />
          </div>
        </div>

        {/* Bottom running-video box: second B-roll clip */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: botBoxY,
            width,
            height: height - BOTBOX_Y,
            overflow: 'hidden',
            borderTop: `${LB_EDGE}px solid #ffffff`,
            boxSizing: 'border-box',
          }}
        >
          <Sequence from={startF} durationInFrames={dur} layout="none">
            <div
              style={{
                position: 'absolute',
                left: 0,
                top: sShot.botShiftY ?? -390,
                width,
                height,
                transform: `scale(${1.02 + 0.05 * (localF / dur)})`,
                transformOrigin: '50% 45%',
              }}
            >
              <OffthreadVideo src={clipSrc(sShot.clip2 || sShot.clip)} muted style={{width, height}} />
            </div>
          </Sequence>
          <div
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              bottom: 0,
              height: 680,
              background:
                'linear-gradient(to top, rgba(10,12,16,0.68) 0%, rgba(10,12,16,0.22) 55%, rgba(10,12,16,0) 100%)',
            }}
          />
        </div>
      </AbsoluteFill>
    );
  };

  // 6. Optional Raw vs Edited wipe (off by default unless shot.kind === 'raw_vs_edited_wipe')
  const renderRawWipeOverlay = (sShot: ShotSpec) => {
    const startF = f(sShot.t0);
    const durF = Math.max(1, f(sShot.t1) - startF);
    const localSec = (frame - startF) / fps;
    const durSec = Math.max(0.1, sShot.t1 - sShot.t0);
    const x = wipeXAt(localSec, durSec, width);
    const rawShow =
      interpolate(x, [240, 420], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}) * pop(startF + 1, 6);
    const editShow = interpolate(width - x, [300, 480], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    const labelTop = captionY + 128;

    const renderBadge = (label: string, hi: boolean, side: 'left' | 'right', show: number) => (
      <div
        style={{
          position: 'absolute',
          top: labelTop,
          [side]: 32,
          opacity: show,
          transform: `scale(${0.85 + 0.15 * show})`,
          transformOrigin: `${side} bottom`,
        }}
      >
        <div
          style={{
            background: PAPER,
            color: INK,
            borderRadius: 20,
            padding: '7px 24px',
            fontFamily: FONT,
            fontSize: 42,
            fontWeight: 900,
            lineHeight: 1.12,
            boxShadow: '0 10px 30px rgba(0,0,0,0.42)',
            whiteSpace: 'nowrap',
          }}
        >
          {hi ? (
            <span style={{background: HI, color: INK, padding: '2px 12px', borderRadius: 10}}>{label}</span>
          ) : (
            label
          )}
        </div>
      </div>
    );

    const rawVideoSrc = sShot.rawClip ? clipSrc(sShot.rawClip) : staticFile(spineFile);

    return (
      <>
        {x > 0.5 ? (
          <AbsoluteFill style={{clipPath: `inset(0 ${width - x}px 0 0)`}}>
            {sShot.rawClip ? (
              <Sequence from={startF} durationInFrames={durF} layout="none">
                <OffthreadVideo
                  src={rawVideoSrc}
                  muted
                  style={{width, height, filter: 'saturate(0.86) contrast(0.95)'}}
                />
              </Sequence>
            ) : (
              <OffthreadVideo
                src={rawVideoSrc}
                muted
                style={{width, height, filter: 'saturate(0.82) contrast(0.93) brightness(0.97)'}}
              />
            )}
          </AbsoluteFill>
        ) : null}
        {x > 0.5 && x < width - 0.5 ? (
          <div
            style={{
              position: 'absolute',
              top: 0,
              left: x - 4,
              width: 8,
              height,
              background: '#ffffff',
              boxShadow: '0 0 18px rgba(0,0,0,0.55)',
            }}
          />
        ) : null}
        {rawShow > 0.01 ? renderBadge(sShot.wipeRawLabel ?? 'Raw', false, 'left', rawShow) : null}
        {editShow > 0.01 ? renderBadge(sShot.wipeEditedLabel ?? 'Edited', true, 'right', editShow) : null}
      </>
    );
  };

  // 7. Warm cream editorial Fact Card
  const renderFactCard = (card: FactCardSpec, idx: number) => {
    const top = card.top ?? 282;
    if (isCleanTalkingHead && top < 1000) return null;
    const s = f(card.t0);
    const e = f(card.t1);
    if (frame < s || frame >= e) return null;
    const p = pop(s, 8);
    const out = interpolate(frame, [e - 4, e], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
    return (
      <div
        key={`card-${idx}`}
        style={{
          position: 'absolute',
          top,
          left: 0,
          width,
          display: 'flex',
          justifyContent: 'center',
          opacity: Math.min(p, out),
          transform: `translateY(${(1 - p) * -14}px) scale(${0.92 + 0.08 * p})`,
          transformOrigin: 'center top',
        }}
      >
        <div
          style={{
            background: PAPER,
            color: INK,
            borderRadius: 28,
            padding: '15px 34px 17px',
            fontFamily: FONT,
            boxShadow: '0 16px 42px rgba(0,0,0,0.34)',
            textAlign: 'center',
            maxWidth: 940,
            border: '2px solid rgba(255,255,255,0.7)',
          }}
        >
          {card.kicker ? (
            <div
              style={{
                fontSize: 27,
                fontWeight: 800,
                letterSpacing: 2.2,
                textTransform: 'uppercase',
                color: MUTED,
                marginBottom: 5,
                whiteSpace: 'nowrap',
              }}
            >
              {card.kicker}
            </div>
          ) : null}
          <div style={{fontSize: 48, fontWeight: 900, lineHeight: 1.14, color: INK, whiteSpace: 'nowrap'}}>
            {renderMarked(card.headline, card.highlights)}
          </div>
          {card.sub ? (
            <div
              style={{
                fontSize: 32,
                fontWeight: 700,
                color: MUTED,
                marginTop: 5,
                lineHeight: 1.15,
                whiteSpace: 'nowrap',
              }}
            >
              {card.sub}
            </div>
          ) : null}
        </div>
      </div>
    );
  };

  // 8. Dark-pill kinetic captions
  const renderCaptions = () => {
    let active: CaptionSpec | null = null;
    for (let i = 0; i < captions.length; i++) {
      if (t >= captions[i].t0 && t < captions[i].t1) {
        active = captions[i];
        break;
      }
    }
    if (!active) return null;

    let clipLeft = 0;
    if (shot.kind === 'raw_vs_edited_wipe') {
      const x = wipeXAt(t - shot.t0, Math.max(0.1, shot.t1 - shot.t0), width);
      if (width - x < 280) return null;
      clipLeft = x;
    }

    const cleanLen = active.text.replace(/==/g, '').length;
    const baseSize = cleanLen > 29 ? 46 : cleanLen > 25 ? 52 : cleanLen > 21 ? 58 : 66;
    const size = Math.round(baseSize * captionScale);
    const emSize = Math.round(size * captionEmphasisScale);
    const padV = Math.round(13 * captionScale);
    const padH = Math.round(28 * captionScale);
    const runs = splitMarked(active.text, active.highlights);

    const isCalm = captionAnimation === 'calm';
    const isCleanText = captionStyle === 'clean_text';
    const animProg = isCalm
      ? interpolate(frame - f(active.t0), [0, 4], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
          easing: Easing.out(Easing.cubic),
        })
      : pop(f(active.t0), 5);
    const wrapTransform = isCalm ? undefined : `scale(${0.92 + 0.08 * animProg})`;
    const wrapOpacity = isCalm ? animProg : Math.min(1, 0.55 + animProg);
    const leftPad = 40;
    const rightPad = Math.max(40, captionRightMargin);

    return (
      <AbsoluteFill style={{clipPath: clipLeft > 0 ? `inset(0 0 0 ${clipLeft}px)` : undefined}}>
        <div
          style={{
            position: 'absolute',
            top: captionY,
            left: leftPad,
            width: Math.max(200, width - leftPad - rightPad),
            display: 'flex',
            justifyContent: 'center',
            transform: wrapTransform,
            opacity: wrapOpacity,
          }}
        >
          <div
            style={
              isCleanText
                ? {
                    textAlign: 'center',
                    fontFamily: FONT,
                    fontWeight: captionWeight,
                    fontSize: size,
                    lineHeight: 1.16,
                    letterSpacing: -0.6,
                    color: CAP_COLOR,
                    padding: '4px 8px',
                    textShadow:
                      '0 3px 10px rgba(0,0,0,0.92), 0 0 22px rgba(0,0,0,0.72), 2px 2px 0 rgba(0,0,0,0.85), -1.5px -1.5px 0 rgba(0,0,0,0.72)',
                    whiteSpace: 'nowrap',
                  }
                : {
                    background: 'rgba(14, 16, 20, 0.80)',
                    borderRadius: Math.round(24 * captionScale),
                    padding: `${padV}px ${padH}px ${padV + 2}px`,
                    textAlign: 'center',
                    fontFamily: FONT,
                    fontWeight: captionWeight,
                    fontSize: size,
                    lineHeight: 1.16,
                    letterSpacing: -0.5,
                    color: CAP_COLOR,
                    boxShadow: '0 10px 30px rgba(0,0,0,0.45)',
                    whiteSpace: 'nowrap',
                  }
            }
          >
            {runs.map((r, i) => (
              <span
                key={i}
                style={{
                  color: r.hi ? HI : CAP_COLOR,
                  fontSize: r.hi && captionEmphasisScale > 1.001 ? emSize : undefined,
                  display: r.hi && captionEmphasisScale > 1.001 ? 'inline-block' : undefined,
                  verticalAlign: r.hi && captionEmphasisScale > 1.001 ? 'baseline' : undefined,
                }}
              >
                {r.s}
              </span>
            ))}
          </div>
        </div>
      </AbsoluteFill>
    );
  };

  // 8b. Persistent small top-corner Brand Logo (never over face, hair, or forehead)
  const renderBrandLogo = (logo?: BrandLogoSpec | null) => {
    if (!logo || !logo.enabled || !logo.file) return null;
    if (isEndCardActive || hasTopBand) return null;
    const posStyle = logo.position === 'top_right' ? {right: logo.marginX ?? 44} : {left: logo.marginX ?? 44};
    return (
      <div
        style={{
          position: 'absolute',
          top: logo.top ?? 120,
          ...posStyle,
          width: logo.width ?? 220,
          opacity: logo.opacity ?? 0.96,
          filter: 'drop-shadow(0 2px 6px rgba(0,0,0,0.88)) drop-shadow(0 0 12px rgba(0,0,0,0.55))',
        }}
      >
        <Img
          src={staticFile(logo.file)}
          style={{
            width: '100%',
            height: 'auto',
            display: 'block',
            borderRadius: logo.borderRadius ?? 0,
          }}
        />
      </div>
    );
  };

  // 8c. Persistent building Memory Points (top_band or side_stack, calm entrance, no bounce)
  const renderMemoryPoints = (mp?: MemoryPointsSpec | null) => {
    if (!mp || !mp.enabled || isEndCardActive) return null;
    const layout = mp.layout ?? 'top_band';
    const items = mp.items ?? [];
    const bg = mp.bgColor ?? PAPER;
    const fg = mp.textColor ?? INK;
    const accent = mp.accentColor ?? '#E78B2F';
    const mutedOp = mp.mutedOpacity ?? 0.58;
    const fs = mp.fontSize ?? (layout === 'top_band' ? 35 : 28);

    const visibleIndices: number[] = [];
    for (let i = 0; i < items.length; i++) {
      if (t >= items[i].t0 - 1e-4) visibleIndices.push(i);
    }
    const newestIdx = visibleIndices.length > 0 ? visibleIndices[visibleIndices.length - 1] : -1;

    const calmReveal = (t0: number) =>
      interpolate(frame - f(t0), [0, 7], [0, 1], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
        easing: Easing.out(Easing.cubic),
      });

    if (layout === 'top_band') {
      const bandH = mp.bandHeight ?? 468;
      const padTop = mp.top ?? 90;
      const padL = mp.marginX ?? 44;
      const padR = mp.rightSafeMargin ?? 140;
      return (
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width,
            height: bandH,
            background: bg,
            borderBottom: `5px solid ${accent}`,
            boxShadow: '0 10px 30px rgba(14,16,20,0.24)',
            padding: `${padTop}px ${padR}px 16px ${padL}px`,
            boxSizing: 'border-box',
            display: 'flex',
            flexDirection: 'column',
            fontFamily: FONT,
          }}
        >
          {brandLogo && brandLogo.enabled && brandLogo.file ? (
            <div style={{marginBottom: 14, display: 'flex', alignItems: 'center'}}>
              <Img
                src={staticFile(brandLogo.file)}
                style={{
                  width: Math.min(brandLogo.width ?? 196, 210),
                  height: 'auto',
                  display: 'block',
                  borderRadius: brandLogo.borderRadius ?? 0,
                }}
              />
            </div>
          ) : null}
          <div style={{display: 'flex', flexDirection: 'column', gap: 8}}>
            {visibleIndices.map((idx) => {
              const item = items[idx];
              const rev = calmReveal(item.t0);
              const isNewest = idx === newestIdx;
              const rowOp = rev * (isNewest ? 1.0 : mutedOp);
              return (
                <div
                  key={`mp-${idx}`}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 14,
                    opacity: rowOp,
                    transform: `translateY(${(1 - rev) * 7}px)`,
                    background: isNewest ? 'rgba(231, 139, 47, 0.16)' : 'transparent',
                    borderLeft: isNewest ? `6px solid ${accent}` : '6px solid transparent',
                    borderRadius: 12,
                    padding: '6px 14px 6px 10px',
                  }}
                >
                  <div
                    style={{
                      width: 34,
                      height: 34,
                      borderRadius: 999,
                      background: isNewest ? accent : fg,
                      color: isNewest ? fg : bg,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontSize: 21,
                      fontWeight: 900,
                      flexShrink: 0,
                    }}
                  >
                    {idx + 1}
                  </div>
                  <div
                    style={{
                      fontSize: fs,
                      fontWeight: isNewest ? 900 : 800,
                      lineHeight: 1.15,
                      letterSpacing: -0.4,
                      color: fg,
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {item.text}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      );
    }

    if (layout === 'overlay_plain') {
      const padTop = mp.top ?? 120;
      const padL = mp.marginX ?? 44;
      const padR = mp.rightSafeMargin ?? 140;
      const lh = mp.lineHeight ?? Math.round(fs * 1.22);
      const txtCol = mp.textColor ?? '#FAF1E4';
      const bStyle = mp.bulletStyle ?? 'number';
      const plainMuted = mp.mutedOpacity ?? 0.9;
      const accentNums = Boolean(mp.accentNumbers);
      return (
        <div
          style={{
            position: 'absolute',
            top: padTop,
            left: padL,
            right: padR,
            display: 'flex',
            flexDirection: 'column',
            fontFamily: FONT,
            pointerEvents: 'none',
          }}
        >
          {visibleIndices.map((idx) => {
            const item = items[idx];
            const rev = calmReveal(item.t0);
            const isNewest = idx === newestIdx;
            const rowOp = rev * (isNewest ? 1.0 : plainMuted);
            const prefix = bStyle === 'dot' ? '• ' : `${idx + 1}. `;
            return (
              <div
                key={`mpp-${idx}`}
                style={{
                  opacity: rowOp,
                  fontSize: fs,
                  lineHeight: `${lh}px`,
                  fontWeight: 800,
                  letterSpacing: -0.4,
                  color: txtCol,
                  textShadow:
                    '0 3px 10px rgba(0,0,0,0.95), 0 0 18px rgba(0,0,0,0.82), 1.5px 1.5px 0 rgba(0,0,0,0.88), -1px -1px 0 rgba(0,0,0,0.72)',
                  whiteSpace: 'nowrap',
                }}
              >
                {accentNums ? <span style={{color: accent}}>{prefix}</span> : prefix}
                {item.text}
              </div>
            );
          })}
        </div>
      );
    }

    // side_stack layout (for comparison or wider shots)
    const sidePos = mp.side === 'right' ? {right: mp.rightSafeMargin ?? 140} : {left: mp.marginX ?? 34};
    return (
      <div
        style={{
          position: 'absolute',
          top: mp.top ?? 220,
          ...sidePos,
          width: mp.width ?? 360,
          display: 'flex',
          flexDirection: 'column',
          gap: 10,
          fontFamily: FONT,
        }}
      >
        {visibleIndices.map((idx) => {
          const item = items[idx];
          const rev = calmReveal(item.t0);
          const isNewest = idx === newestIdx;
          const rowOp = rev * (isNewest ? 0.98 : mutedOp);
          return (
            <div
              key={`mps-${idx}`}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                opacity: rowOp,
                transform: `translateY(${(1 - rev) * 7}px)`,
                background: isNewest ? bg : 'rgba(250, 241, 228, 0.88)',
                borderLeft: `6px solid ${isNewest ? accent : fg}`,
                borderRadius: 16,
                padding: '10px 14px',
                boxShadow: '0 8px 24px rgba(0,0,0,0.32)',
              }}
            >
              <div
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: 999,
                  background: isNewest ? accent : fg,
                  color: isNewest ? fg : bg,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 18,
                  fontWeight: 900,
                  flexShrink: 0,
                }}
              >
                {idx + 1}
              </div>
              <div
                style={{
                  fontSize: fs,
                  fontWeight: isNewest ? 900 : 800,
                  lineHeight: 1.15,
                  color: fg,
                }}
              >
                {item.text}
              </div>
            </div>
          );
        })}
      </div>
    );
  };

  // 9. Editorial End CTA (top_card | lower_pill | end_card)
  const renderEndCta = (cta?: EndCtaSpec | null) => {
    if (!cta || !cta.enabled) return null;
    const mode = cta.mode ?? 'top_card';
    const st = f(cta.start_s);
    if (frame < st) return null;

    if (mode === 'end_card') {
      const totalF = Math.max(1, props.durationInFrames - st);
      const localF = frame - st;
      const prog = clamp(localF / totalF, 0, 1);
      const fadeIn = interpolate(localF, [0, 6], [0, 1], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
      });
      const p = pop(st + 1, 9);
      const bg = cta.bgColor ?? PAPER;
      const fg = cta.textColor ?? INK;
      const accent = cta.accentColor ?? HI;
      const urlText = cta.url ?? cta.handle;
      // Gentle living gradient + smooth accent bar motion keeps card calm and avoids freeze-frame hits
      const gradX = 28 + 44 * prog;
      const gradY = 22 + 52 * prog;
      const barW = 140 + 460 * prog;

      return (
        <AbsoluteFill
          style={{
            opacity: fadeIn,
            background: `radial-gradient(circle at ${gradX}% ${gradY}%, #ffffff 0%, ${bg} 55%, #efe3cf 100%)`,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '0 72px',
            boxSizing: 'border-box',
          }}
        >
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              textAlign: 'center',
              transform: `translateY(${(1 - p) * 18 - 8 * prog}px) scale(${0.96 + 0.04 * p + 0.025 * prog})`,
              fontFamily: FONT,
            }}
          >
            {cta.logoFile ? (
              <Img
                src={staticFile(cta.logoFile)}
                style={{
                  width: cta.logoWidth ?? 460,
                  height: 'auto',
                  display: 'block',
                  marginBottom: 42,
                }}
              />
            ) : null}
            <div
              style={{
                width: barW,
                height: 7,
                borderRadius: 999,
                background: accent,
                marginBottom: 42,
              }}
            />
            {cta.badge ? (
              <div
                style={{
                  background: fg,
                  color: accent,
                  fontSize: 28,
                  fontWeight: 900,
                  letterSpacing: 2.2,
                  padding: '8px 24px',
                  borderRadius: 999,
                  textTransform: 'uppercase',
                  marginBottom: 22,
                }}
              >
                {cta.badge}
              </div>
            ) : null}
            <div
              style={{
                fontSize: 72,
                fontWeight: 900,
                lineHeight: 1.12,
                letterSpacing: -1.2,
                color: fg,
              }}
            >
              {renderMarked(cta.title, cta.highlights)}
            </div>
            {cta.sub ? (
              <div
                style={{
                  fontSize: 34,
                  fontWeight: 700,
                  color: MUTED,
                  marginTop: 18,
                  lineHeight: 1.2,
                }}
              >
                {cta.sub}
              </div>
            ) : null}
            {urlText ? (
              <div
                style={{
                  marginTop: 40,
                  background: accent,
                  color: fg,
                  fontSize: 44,
                  fontWeight: 900,
                  letterSpacing: -0.4,
                  padding: '18px 46px',
                  borderRadius: 999,
                  boxShadow: '0 14px 36px rgba(14,16,20,0.16)',
                  whiteSpace: 'nowrap',
                }}
              >
                {urlText}
              </div>
            ) : null}
            {cta.phone ? (
              <div
                style={{
                  fontSize: 34,
                  fontWeight: 800,
                  color: MUTED,
                  marginTop: 22,
                  whiteSpace: 'nowrap',
                }}
              >
                {cta.phone}
              </div>
            ) : null}
          </div>
        </AbsoluteFill>
      );
    }

    if (mode === 'lower_pill') {
      const p = pop(st, 8);
      const top = cta.top ?? captionY;
      const accent = cta.accentColor ?? HI;
      const fg = cta.textColor ?? INK;
      const bg = cta.bgColor ?? PAPER;
      const urlText = cta.url ?? cta.handle;
      return (
        <div
          style={{
            position: 'absolute',
            top,
            left: 0,
            width,
            display: 'flex',
            justifyContent: 'center',
            opacity: p,
            transform: `translateY(${(1 - p) * 16}px) scale(${0.92 + 0.08 * p})`,
            transformOrigin: 'center bottom',
          }}
        >
          <div
            style={{
              background: bg,
              color: fg,
              borderRadius: 28,
              padding: '18px 38px 20px',
              fontFamily: FONT,
              boxShadow: '0 16px 44px rgba(0,0,0,0.42)',
              textAlign: 'center',
              maxWidth: 920,
              border: `3px solid ${accent}`,
            }}
          >
            <div style={{fontSize: 50, fontWeight: 900, lineHeight: 1.12, color: fg, whiteSpace: 'nowrap'}}>
              {renderMarked(cta.title, cta.highlights)}
            </div>
            {urlText ? (
              <div
                style={{
                  display: 'inline-block',
                  marginTop: 12,
                  background: accent,
                  color: fg,
                  fontSize: 34,
                  fontWeight: 900,
                  padding: '6px 26px',
                  borderRadius: 999,
                  whiteSpace: 'nowrap',
                }}
              >
                {urlText}
              </div>
            ) : null}
          </div>
        </div>
      );
    }

    const top = cta.top ?? 282;
    if (isCleanTalkingHead && top < 1000) return null;
    const p = pop(st, 9);
    return (
      <div
        style={{
          position: 'absolute',
          top,
          left: 0,
          width,
          display: 'flex',
          justifyContent: 'center',
          opacity: p,
          transform: `translateY(${(1 - p) * -16}px) scale(${0.92 + 0.08 * p})`,
          transformOrigin: 'center top',
        }}
      >
        <div
          style={{
            background: PAPER,
            color: INK,
            borderRadius: 30,
            padding: '20px 38px 22px',
            fontFamily: FONT,
            boxShadow: '0 18px 48px rgba(0,0,0,0.42)',
            textAlign: 'center',
            width: 920,
            border: '3px solid #ffffff',
          }}
        >
          {cta.badge ? (
            <div
              style={{
                display: 'inline-block',
                background: INK,
                color: HI,
                fontSize: 26,
                fontWeight: 900,
                letterSpacing: 2,
                padding: '6px 20px',
                borderRadius: 999,
                textTransform: 'uppercase',
                marginBottom: 10,
              }}
            >
              {cta.badge}
            </div>
          ) : null}
          <div style={{fontSize: 52, fontWeight: 900, lineHeight: 1.14, color: INK, whiteSpace: 'nowrap'}}>
            {renderMarked(cta.title, cta.highlights)}
          </div>
          {cta.phone ? (
            <div
              style={{
                fontSize: 40,
                fontWeight: 900,
                color: INK,
                marginTop: 12,
                letterSpacing: -0.4,
                whiteSpace: 'nowrap',
              }}
            >
              {cta.phone}
            </div>
          ) : null}
          {cta.handle ? (
            <div style={{fontSize: 31, fontWeight: 700, color: MUTED, marginTop: 7, whiteSpace: 'nowrap'}}>
              {cta.handle}
            </div>
          ) : null}
        </div>
      </div>
    );
  };

  const isPipOverBroll = shot.kind === 'pip_speaker_over_broll';
  const isBrollOverSpeaker = shot.kind === 'pip_broll_over_speaker';

  return (
    <AbsoluteFill style={{background: DARK}}>
      {isPipOverBroll
        ? renderBrollWithSpeakerPip(shot)
        : shot.kind === 'letterbox_3box'
          ? renderLetterbox3Box(shot)
          : shot.kind === 'broll_full'
            ? renderBrollFull(shot)
            : shot.kind === 'raw_vs_edited_wipe'
              ? renderSpeakerFull(shot, EDIT_GRADE)
              : renderSpeakerFull(shot)}

      {isBrollOverSpeaker ? renderBrollPipWindow(shot) : null}
      {shot.kind === 'raw_vs_edited_wipe' ? renderRawWipeOverlay(shot) : null}

      {renderBrandLogo(brandLogo)}
      {renderMemoryPoints(memoryPoints)}
      {factCards.map((c, idx) => renderFactCard(c, idx))}
      {!isEndCardActive ? renderCaptions() : null}
      {renderEndCta(endCta)}
    </AbsoluteFill>
  );
};
