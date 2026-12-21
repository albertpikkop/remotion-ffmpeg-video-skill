export type ShotKind =
  | 'talking'
  | 'pip_speaker_over_broll'
  | 'pip_broll_over_speaker'
  | 'letterbox_3box'
  | 'raw_vs_edited_wipe'
  | 'broll_full'
  | 'end_hold';

export type ShotSpec = {
  t0: number;
  t1: number;
  kind: ShotKind;
  scaleFrom?: number;
  scaleTo?: number;
  panX?: number;
  panY?: number;
  clip?: string;
  clip2?: string;
  rawClip?: string;
  zoomFrom?: number;
  zoomTo?: number;
  origin?: string;
  brollShiftY?: number;
  midShiftY?: number;
  botShiftY?: number;
  topEyeY?: number;
  topScale?: number;
  topScrim?: number;
  hidePipAt?: number;
  pipSide?: 'right' | 'left';
  pipTop?: number;
  pipScale?: number;
  wipeRawLabel?: string;
  wipeEditedLabel?: string;
};

export type FactCardSpec = {
  t0: number;
  t1: number;
  kicker?: string;
  headline: string;
  highlights?: string[];
  sub?: string;
  top?: number;
};

export type CaptionSpec = {
  t0: number;
  t1: number;
  text: string;
  highlights?: string[];
};

export type EndCtaMode = 'top_card' | 'lower_pill' | 'end_card';

export type EndCtaSpec = {
  enabled: boolean;
  mode?: EndCtaMode;
  start_s: number;
  badge?: string;
  title: string;
  sub?: string;
  url?: string;
  highlights?: string[];
  phone?: string;
  handle?: string;
  top?: number;
  logoFile?: string;
  logoWidth?: number;
  bgColor?: string;
  textColor?: string;
  accentColor?: string;
};

export type BrandLogoSpec = {
  enabled: boolean;
  file: string;
  position?: 'top_left' | 'top_right';
  width?: number;
  top?: number;
  marginX?: number;
  opacity?: number;
  borderRadius?: number;
};

export type ThemeSpec = {
  highlight?: string;
  ink?: string;
  paper?: string;
  muted?: string;
  dark?: string;
  captionColor?: string;
};

export type MemoryPointItem = {
  t0: number;
  text: string;
};

export type MemoryPointsLayout = 'top_band' | 'side_stack' | 'overlay_plain';

export type MemoryPointsSpec = {
  enabled: boolean;
  layout?: MemoryPointsLayout;
  bandHeight?: number;
  videoShiftY?: number;
  top?: number;
  side?: 'left' | 'right';
  width?: number;
  marginX?: number;
  rightSafeMargin?: number;
  fontSize?: number;
  lineHeight?: number;
  bulletStyle?: 'number' | 'dot';
  accentNumbers?: boolean;
  mutedOpacity?: number;
  bgColor?: string;
  textColor?: string;
  accentColor?: string;
  items: MemoryPointItem[];
};

export type CaptionStyle = 'pill' | 'clean_text';
export type CaptionAnimation = 'pop' | 'calm';

export type OverlayMode = 'standard' | 'clean_talking_head';

export type ReelProps = {
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  spineFile: string;
  overlayMode?: OverlayMode;
  brandLogo?: BrandLogoSpec | null;
  memoryPoints?: MemoryPointsSpec | null;
  captionY: number;
  captionScale?: number;
  captionStyle?: CaptionStyle;
  captionEmphasisScale?: number;
  captionAnimation?: CaptionAnimation;
  captionWeight?: number;
  captionRightMargin?: number;
  faceTrack: [number, number, number][];
  shots: ShotSpec[];
  factCards: FactCardSpec[];
  captions: CaptionSpec[];
  endCta?: EndCtaSpec | null;
  theme?: ThemeSpec;
};
