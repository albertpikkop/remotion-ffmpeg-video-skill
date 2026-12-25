# Changelog

## v0.6.0, 25 December 2026

What is new for a user of the Raw to Reel engine:

- **A short plan.** You listen to the recording once, write one short plan file (`short.json`),
  and `make-plan` builds the full plan for you. Then one preview, one render, one check. It
  is much faster than before, and you write no code for a reel. Start with `engine/SKILL.md`.
- **The colours of your footage are never changed.** No grade, and nothing dark laid over the
  picture. A plan that asks for it is refused. iPhone HDR clips go through Apple's own
  converter on a Mac.
- **More checks on the finished video.** It now looks for a frozen picture, black pictures or
  a black or covered last card, flashes at cuts, clipped words judged by sound (not only by
  the transcript), and words on the face.
- **Two new options in the plan** (they are not checks): `swap` puts a word on the picture
  that the speaker's hand knocks away while another word drops in, and `still_screen` takes
  the text off a screen behind the speaker (it needs OpenCV and a phone on a stand).
- **New documents:** `engine/SHORT-PLAN.md` (how to write the short plan) and
  `engine/REFERENCE.md` (every setting and check). `SKILL.md` and
  `references/raw-to-reel.md` now describe this short way, and the old advice about a "clean
  grade" is gone.
- Earlier changes that were waiting for a release (below, under "Earlier engine changes")
  are part of this version.

### Earlier engine changes in this version

- `engine/raw_to_reel.py` eyes-and-mouth `face_clearance` QA gate, fast `preview-sheet`, brand caption styling, and B-roll focus cropping:
  - Extends `qa.safe_area` in `schema.py` and `qa.py` to measure `memory_points` bounds and enforce
    `face_clearance` (`eyebrow_y_min_px`, `min_eyebrow_gap_px`, `mouth_y_min_px`, `mouth_y_max_px`,
    `min_mouth_gap_px`) as automated QA gate `face_clearance_pass` so neither insights nor captions
    ever overlap eyes or mouth.
  - Adds `raw_to_reel.py preview-sheet` subcommand to render up to 12 `qa.preview_picks` stills
    into a large `540x960`-tile contact sheet PNG before a full render, plus `broll[].focus_x` /
    `focus_y` portrait focus cropping in `spine.py`, `caption_weight` and `theme.captionColor` for
    brand-matched `clean_text` captions, and `memory_points.accent_numbers` in `Reel.tsx`. Expands
    unit suite to 32 passing tests; updated `SKILL.md` and `README.md`.
- `engine/raw_to_reel.py` clean-text captions, emphasis sizing, safe-area QA gate, and `overlay_plain`:
  - Adds `caption_style` (`"pill" | "clean_text"` for clean boxless white text with soft dark
    shadow/outline), `caption_emphasis_scale` (`1.0..1.45` to enlarge `==highlighted==` anchor
    words alongside emphasis colour), and `caption_animation` (`"pop" | "calm"` for smooth
    non-bouncy fade) in `schema.py`, `spine.py`, `types.ts`, and `Reel.tsx`.
  - Adds `qa.safe_area` (`enabled`, `top_px`, `bottom_px`, `right_px`, `left_px`) validated upfront
    in `schema.py`, constrained in `Reel.tsx` caption margins, and measured via Pillow font glyph
    metrics across all captions and overlays as automated QA gate `safe_area_bounds_pass` in
    `qa.py`. Extends `build_preview_sheet` to render 7 to 9 preview picks in a 3x3 grid.
  - Adds `layout: "overlay_plain"` to `memory_points` in `schema.py`, `spine.py`, `types.ts`, and
    `Reel.tsx` for transparent, plain white text with soft dark drop shadow directly over
    full-frame footage (no band, card, pill, highlight bar, or circle badges; supports
    `bullet_style: "number" | "dot"`, `line_height`, calm non-bouncy fade-in, newest point full
    white and earlier points dimmed). Expands unit suite to 31 passing tests; updated `SKILL.md`
    and `README.md`.
- `engine/raw_to_reel.py` persistent building `memory_points` and `caption_scale`:
  - Adds reusable `memory_points` plan option (1 to 5 concise spoken bullet points that appear as
    spoken and stay visible until the end card, calm non-bouncy entrance, newest point highlighted
    and earlier points gently dimmed) in `schema.py`, `audio_cuts.py` (automatic timeline remap
    when `pause_tightening` is enabled), `spine.py`, `types.ts`, and `Reel.tsx`.
  - Supports `layout: "top_band"` (clean brand band at top holding logo and building list while
    reframing speaker footage cleanly below via `band_height` and `video_shift_y`) and
    `layout: "side_stack"`, plus optional `caption_scale` (`0.65..1.15`). Expands unit suite to
    30 passing tests.
- `engine/raw_to_reel.py` corner brand logo, end-card / lower-pill CTA modes, and end-tail QA bounds:
  - Adds first-class `brand_logo` plan option (`enabled`, `path`, `position: "top_left" | "top_right"`,
    `width: 60..420`, `top: 80..260`, `margin_x`, `opacity`, `border_radius`) in `schema.py`, `spine.py`,
    and `Reel.tsx` to display a real brand logo asset in a safe top corner without touching the face,
    hair, or forehead.
  - Extends `end_cta` with `mode: "top_card" | "lower_pill" | "end_card"`: `"lower_pill"` places a CTA
    low in the caption zone after the last caption ends, and `"end_card"` fades cleanly into a branded
    full-screen end card after a short trimmed face tail (with `title`, `url`, optional `logo_path`,
    `bg_color`, `text_color`, `accent_color`, validated never to overlap captions).
  - Adds optional `qa.max_end_hold_s`, `face_tail_acoustic_s`, and `end_card_duration_s` to `qa.py` so
    short end tails (e.g. ~0.4 s on the speaker's face before a 1.5 to 2 s end card) are QA-verified
    against both clipped final words and dead silent stares. Expands unit suite to 29 tests.
- `engine/raw_to_reel.py` clean cuts, natural talking-head layout, and dead-air QA:
  - Adds `engine/audio_cuts.py` for SNR-adaptive waveform speech detection (ignoring detached
    breath inhales while preserving soft word endings), automatic edge trimming and intra-piece
    pause splitting (`source.pause_tightening`), monotonic timeline remapping of shots, captions,
    cards, face track, and CTA, and centered equal-power audio crossfades (`crossfade_ms: 20`)
    with zero clicks and zero A/V drift.
  - Upgrades `engine/qa.py` to 9 gates: fails on both clipped words (`< 150 ms` pre-cut or
    clipped onset) and dead air above `350 ms` at any cut (`cut_dead_air_le_max_ms`) or anywhere
    inside speech (`internal_silences_le_max_ms`), and reports `longest_silence_ms` and its
    window in `qa-report.json`.
  - Adds `overlay_mode: "clean_talking_head"` in `engine/schema.py` and `engine/template/src/Reel.tsx`
    so close-up talking heads keep head and face completely clear (forbids top-strip cards and
    top-strip CTA over the head, defaults camera scale to `1.0`, allows low captions up to
    `caption_y: 1420` below the chin). Clarifies privacy blur is off unless private content is on
    screen. Expands unit suite to 26 tests.
- `engine/raw_to_reel.py` (single script-first Raw-to-Reel standard): adds the reusable
  JSON-driven CLI engine (`raw_to_reel.py`, `schema.py`, `spine.py`, `qa.py`, `privacy_blur.py`,
  `remotion_env.py`, macOS Apple Vision `matte.swift`, locked Remotion `engine/template/`,
  `examples/sample-reel-plan.json`, bundled Inter Bold/ExtraBold/Black TTFs + `Inter-OFL.txt`,
  and `tests/test_engine.py`). Replaces per-reel custom Remotion/FFmpeg coding with a 2-turn AI
  workflow (Turn 1: `probe-transcribe`, `edit-plan.json`, `< 1 s` `validate-plan`; Turn 2:
  deterministic `render`, 7-gate `qa-report.json`, 1-image 6-frame preview PNG, atomic `chmod 444`
  freeze). Heavy rendering stays on local Mac/workstation hardware, never low-RAM servers.
  Updated `SKILL.md`, `README.md`, `references/raw-to-reel.md`, `scripts/check_package.py`,
  `scripts/release-assets.sha256`, `scripts/test_check_package.py`, and CI workflow.
- reel-basic: the render's concurrency is no longer hardcoded to 2 in `scripts/render.mjs`. `remotion.config.ts` sets it
  from memory (1 under 12 GB, 2 above) and `GT_RENDER_CONCURRENCY` (1 to 8) overrides it; `scripts/test-concurrency.mjs`
  checks both. The kit's laptop installer pins the same Remotion, so reel-basic now uses Remotion 4.0.546, React 19.3.1
  and the same dev packages as the installer (it was 4.0.550).
- raw-to-reel: the same two changes. `remotion.config.ts` sets concurrency from memory (1 under 12 GB, 2 above),
  `GT_RENDER_CONCURRENCY` (1 to 8) overrides it in `scripts/render.mjs`, and the template moves to Remotion 4.0.546
  and React 19.3.1.
- raw-to-reel: `npm run smoke` (scripts/smoke-test.mjs), a render test with stand-in clips, like reel-basic's. `check-edit.mjs`
  takes an optional `--public=DIR`. The smoke render has not yet run on a laptop; raw-to-reel's Remotion 4.0.546 move
  was tested with `npm test`, `tsc` and the tools tests, not with a render.

## v0.5.0, 18 December 2026

- Raw to Reel, the advanced recipe after the class 2 reel: `references/raw-to-reel.md` (the look,
  nine lessons, a master prompt the student fills in) and `template/raw-to-reel`, a Remotion
  project. A raw talking-head video plus the student's own B-roll becomes a 30 to 50 s vertical
  reel: word-by-word captions with the spoken word lit up, plain fact cards, an end card, and four
  effects as components (raw vs edited wipe, picture-in-picture with running video, letterbox with
  running video in the boxes, punch-in). The shots, words, cards and call to action are in
  `edit.json`; the example is made up.
- `npm run check` (and the composition itself) refuses an edit with a gap between shots, a still
  picture or an empty box, text outside y 270 to 1248, a card over the eyes or mouth, a first word
  after 1.5 s, a shot over 3 s with nothing changing, an effect outside 1.5 to 3 s, fewer than 3
  kinds of effect, or less than 0.5 s after the last word. `npm run render` checks, then renders to
  a new dated file with an already installed browser.
- Tools, Python and FFmpeg only: `build_spine.py` (cut piece by piece, frame counts checked, sound
  cut to the same length, joins written down), `outpoints.py` (is each piece cut in silence),
  `cutcheck.py` (on the rendered file: no word cut, at least 150 ms after the last word, the voice
  died away, 0.5 s at the end), `sheets.py` (contact sheets), `freeze.py` (read-only copy named by
  its SHA-256). `scripts/words.mjs` gives word times with the whisper.cpp the class 2 reel
  installed, and never downloads.
- macOS only: `tools/mac/matte.swift` (Apple Vision person matte) and `tools/mac/blur_screen.py`
  (blurs private screens behind the speaker, not the speaker; needs numpy and OpenCV, installed
  only after a yes).
- Tests: `npm test` (the rules) and `python3 tools/test_tools.py` (the tools on synthetic tones and
  test patterns), both run in CI. Tested on an Apple silicon Mac with synthetic clips: a 31.5 s
  render, the matte and the blur. Not yet tried on Windows or with real owner footage.
- The release check allows the new template's code, documents and its own JSON, and refuses its
  working folders (raw, out, work, frozen, node_modules), clips and fonts copied in.

## v0.4.0, 16 December 2026

- `template/reel-basic`: a tested Remotion project for the Basic course class 2 reel. Phone
  clips plus `reel.json` give a 9:16 reel under 30 seconds: the opening line on screen from
  the first frame, word-timed captions with key words in yellow, one or two sticky-note fact
  cards, a punch-in at least every 2.4 seconds, a large call to action, and a cover JPG.
- `prep_clips.py`: FFmpeg preparation of phone footage (rotation, 4K and 60 fps, HDR, no sound,
  location data removed, landscape cropped and reported), with a manifest of lengths and where
  the speaking starts.
- `transcribe.mjs`: on-laptop speech-to-text (whisper.cpp) for word timings; the owner's
  corrected line is what shows.
- `check-reel.mjs`: the five class-2 rules checked before any render.
- After the first review: the call to action is a solid 2.5 s end card after the last shot,
  so no other text can show under it; the check tests every text layer for overlap. Shot
  labels are a test-mode overlay (`"guide": true`), never in the clips. Caption pages break at
  phrase ends, with a check rule. The render is H.264 CRF 21 capped at 4 Mbit/s, AAC 128k,
  faststart, checked by `verify-render.mjs` (under 15 MB); the 24 s sample is 8.6 MB, was 70 MB.
- After the Hinglish check: speech-to-text defaults to Hinglish in Roman letters (model small,
  English language setting, a Roman Hinglish example prompt); `--english` for English-only
  speakers; `--hi` removed (it gave Devanagari or Urdu script). On 3 synthetic Hinglish clips: 75%
  of words exact, 88% close, against 24% for the old default. `npm run lines` puts what was heard
  next to each line for the owner's AI to correct; the check fails a line that does not match the
  speech, such as an English translation. Caption pages keep Hindi phrases together (no page ends
  on har, apni, hamari; none starts with se, ko, ke liye), up to 20 letters. Stars may hold several
  words.
- After the real-footage preview: on-screen text never leaves a short word or number alone on a
  line. Numbers stay with their word ("Sector 7,", "in 5 days"), short linking words go with the
  next word, lines wrap evenly, and text shrinks to fit its box (down to 70%). The end-card line
  fits one line. Caption pages never split a number phrase ("Rs 500", "2 BHK"). The check fails
  a line holding only a short word, and any text block that does not fit.
- Measured on Linux, limited to 2 GB and 4 threads: 24 seconds rendered in 1 minute 53 seconds.
  Not yet tried on a Mac, on Windows, or with real owner footage.
- A short hook, caption page, end card or cover takes as
  few lines as it can (down to 75 to 80% size). Punjabi linking words (de, vich, naal) and light
  verbs (karna) stay with the word before them, "square feet" stays whole, and an adjective such
  as achha goes with its noun.
- After the safety review: the owner's files are never replaced. `npm run smoke` is the render test
  and runs in its own `smoke-test/<date>-<time>` folder; the test clip maker refuses `raw` and any
  existing file, and the README no longer deletes `raw`. `npm run render` and `npm run cover` run
  the check, render to a new name, verify it, and only then keep it, moving the old reel or cover
  to a dated name; overwriting is off. Prep stops before making anything when two clips map to the
  same output. Render, cover and stills use only the browser `npm run setup` installed and stop
  with that command if it is missing, never downloading one mid-job. `npm run setup` installs the
  browser and speech-to-text with no clips needed; transcription says what to do when
  `public/clips` is missing or empty and writes its WAV to the system temp folder, always removed.
  `npm run prep` uses `py -3` on Windows. `scripts/release.sh` packages committed files only (git
  archive), refuses an unclean tree, and refuses a package with any WAV, clip, render or a
  non-empty caption index; `--check` packages and checks without releasing. The caption check is
  described as a rough comparison, prints a NOTE for a shot where nothing was heard, and the
  owner reads every line. The licence summary is replaced by a link to Remotion's own terms.
- After the second safety review: the release check is an allowlist (`scripts/check_package.py`):
  only the sample reel, sample cover and font pinned by SHA-256, code and documents, and the
  template's own JSON may ship; the caption index must be empty and `reel.json` must be the
  made-up sample with no heard text or said marks. The archive is built in a temp folder and
  reaches `dist/` only after the check passes; `scripts/test_check_package.py` tests the check.
  The test clip maker refuses any folder that is not empty. Each render writes to its own
  candidate name; promotion holds a lock and replaces the reel in one rename, so a failed
  replacement leaves the current file in place. The cover runs the reel check first. Both the
  reel and the cover are decoded in full before they are kept. Windows needs an x64 laptop.
- Captions no longer end a page on "social", "digital", "online" or "local", so "social
  media" stays on one page.
- After the merge review: the release check keeps the old working-folder rules beside the
  allowlist (nothing from raw, out, smoke-test, whisper or node_modules, no clip or manifest in
  public/clips, no WAV), and `smoke-reel.json` is pinned by SHA-256. The render lock is taken
  over only when the process that holds it has ended, never because it is old. Every text block,
  the cover included, must fit the frame's width as well as its line count. A refused rename (on
  Windows, a reel open in a player) says where the new, checked file is. Stills go to a new
  folder each run. The README gives the browser download size per system and says Mac and
  Windows are not yet tried.
- Client text guard (`scripts/client_guard.py`): a pre-commit and a commit-msg hook, a CI job and
  the package check refuse added lines or messages matching a private client denylist kept
  outside the repo (`CLIENT_DENYLIST`), and any transcript-like file under a template folder.
  One test line that still held a client's phrase now uses neutral words.

## v0.3.0, 4 September 2026

Rewritten after a cold review of the skill and a second cold review of the three-skill journey.

- Plugin layout, so one marketplace (`ashishpunj`) installs all three skills on Claude Code.
- Stage 0, the machine first: FFmpeg, Node, Python checks with the install command per system,
  a non-interactive scaffold, the render browser fetched once, the audit script by absolute
  path, every command Windows-safe. Asks before installing anything.
- A beginner front door: reads `BUSINESS-TRUTH.md`, a default contract (1080 by 1920, 30 fps,
  H.264, local review) as labelled assumptions, at most three questions, stand-down for small
  edits, tell-before-change for existing projects.
- `media_audit.py`: a decode with errors is `FAIL`; a probe alone is `PROBED`, never `PASS`;
  the receipt no longer swallows the output on a rerun.
- Checks the student does: play the file, open two frames, carried as [PENDING] until answered.
- One direct H.264 render for graphics-only work; lower concurrency when unstable.
- The check in the noguess shape with an inline fallback; Next time into the truth file.
- Exercise: a named font, a hex colour, a duration window, and "you watched it".

## v0.2.0, 3 September 2026

The video skill kept separate from the CRM skill (its own repo).

## v0.1.0, 3 September 2026

First public version.
