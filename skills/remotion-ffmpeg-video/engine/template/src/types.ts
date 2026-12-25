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
  centerX?: number;
  brollShiftY?: number;
  midShiftY?: number;
  botShiftY?: number;
  topEyeY?: number;
  topScale?: number;
  hidePipAt?: number;
  pipSide?: 'right' | 'left';
  pipTop?: number;
  pipScale?: number;
  logoInk?: 'dark' | 'light' | 'none'; // which logo and offer line can be read on this shot, or a shot without them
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
  style?: 'light' | 'dark';
  start_s: number;
  badge?: string;
  title: string;
  tagline?: string; // dark end card: words under the logo, ==key words== in the accent colour, \n for a new line
  taglineSize?: number; // its size in pixels; a small one makes the title the largest text of the card
  titleSize?: number;
  button?: boolean; // false: the last line is plain text with the arrow, not a filled button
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
  coversFrame?: number; // full card: the first frame on which it covers the whole picture; it comes up until then
  footageUntil?: number; // large words: until this frame the footage is drawn under the card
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

// Words on the picture: places, colours and times come ready-made from headline_panel.py, the template only draws them
export type Paint = {fill: string; edge: string | null}; // edge: the outline that keeps the letters readable, or none

export type PlacedText = {x: number; y: number; size: number; text: string};

export type PlacedWord = PlacedText & Paint & {
  litFrame: number;
};

export type PlacedItem = PlacedWord & {
  marker?: {x: number; y: number; side: number; boxed: boolean}; // the place of the little box and its tick; a plain list has none
  tickFrame?: number;
  tickFill?: string;
  tickEdge?: string;
};

// The last word of a page gives way to another one in the same place
type SwapWords = PlacedText & Paint & {
  width: number;
  oldWidth: number;
  shot: Paint;
};

// His hand sweeps through the old word and takes it along; the new one drops into its place
export type KnockSwap = SwapWords & {
  how: 'knock';
  hitFrame: number;
  landFrame: number;
  push: [number, number]; // the way his hand goes: how far the old word flies, right and down
};

// The old word is shot off the wall and the new one is shot into its place, letter by letter, both from his hand
export type ShotSwap = SwapWords & {
  how: 'shot';
  outFrame: number; // his hand lets go: the shot at the old word
  hitFrame: number;
  loadFrame: number; // the new word sits small in his hand
  hand: [number, number, number][]; // frame, x, y on the screen
  letters: {text: string; x: number; from: number; to: number}[];
};

export type WordSwap = KnockSwap | ShotSwap;

export type HeadlinePage = {
  kind: 'phrase' | 'stack';
  t0: number;
  t1: number;
  words?: PlacedWord[];
  items?: PlacedItem[];
  note?: PlacedText & Paint;
  swap?: WordSwap;
};

export type PanelLogo = {light: string; dark: string; x: number; y: number; w: number; h: number};

// The line beside the logo: x is its right end, and it may say something else (or nothing) later on
export type PanelTag = Omit<PlacedText, 'text'> & {
  parts: {text: string; from: number; to: number}[]; // in frames
  paint: Record<'dark' | 'light', {text: Paint; key: Paint}>;
};

export type HeadlinePanelSpec = {
  enabled: boolean;
  edge: number; // outline of the letters, as a share of their size
  noteEdge: number;
  tracking: number;
  pages: HeadlinePage[];
  logo?: PanelLogo | null;
  tag?: PanelTag;
};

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
  headlinePanel?: HeadlinePanelSpec | null;
  captionY: number;
  captionScale?: number;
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
