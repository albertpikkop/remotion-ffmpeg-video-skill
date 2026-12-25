# Raw-to-Reel Engine (JSON-Driven, Zero Custom Code Per Reel)

Turn any raw talking-head video (`.mov`/`.mp4`) and B-roll clips into a verified 1080x1920 vertical MP4 using **one reusable CLI and one compact `edit-plan.json`**.

Zero custom TSX per reel. Zero custom Python per reel. Zero package downloads during renders.

## The Colour Rule

**The colours of a video are never changed, and nothing dark is laid over the picture: not on the speaker, not on a scene.**
No grade, no colour table, no sharpening, no dark top or bottom, no dimmed wall, no box behind captions, no shadow around cards and picture windows. A plan that asks for one of these is refused, a colour setting also where the engine would not read it (`broll[]`, `shots[]`, at the top).
Words stay readable through their own outline or soft shadow and through their place. Over the picture only letters and logos have such a shadow, and it stays within about 15 px of them.

iPhones film in HDR. Such clips go through Apple's own converter (`hdr_to_sdr.swift`) and nothing else, so **HDR clips need a Mac** with `swiftc` (Xcode command line tools). Any other machine refuses them with a clear message. The file itself says whether it is HDR, no setting is needed.

---

## The 2-Turn AI Workflow (the long way)

**The usual way is shorter: `SKILL.md` and `SHORT-PLAN.md`.** There you write a short plan and `make-plan` builds `edit-plan.json`. What follows here is for a plan you write by hand, for example with captions instead of large words.

Instead of spending 15 to 30 turns writing custom spine, Remotion, blur, QA, and preview scripts for every reel:

### Turn 1: Intake and Editorial Plan (~60 to 100 lines of JSON)

1. Run `probe-transcribe`:
   ```bash
   python3 raw_to_reel.py probe-transcribe \
     --input /path/to/raw-speaker.mov \
     --out /tmp/reel-work \
     --prompt "Optional domain keywords for transcription"
   ```
2. Read `/tmp/reel-work/intake.json` (word-level timestamps, natural silence cut candidates `>= 150 ms`, HDR/GPS detection, recommended room-tone window) and inspect the single `/tmp/reel-work/intake-grid.png` (spots background screens, license plates, or old overlays using 200px `y` ruler ticks in **1 image**).
3. Author `edit-plan.json` (pieces, shots, captions or large words, fact cards, end CTA, optional privacy blur boxes, banned terms) and check it. This takes 10 to 20 seconds for a one-minute video and finds what would otherwise fail only after the render (see "The Plan Check"):
   ```bash
   python3 raw_to_reel.py validate-plan \
     --plan /tmp/reel-work/edit-plan.json \
     --assets-dir /path/to/sources
   ```

### Turn 2: Deterministic Render, Automated QA, and 1-Image Visual Check

1. Run `render`:
   ```bash
   python3 raw_to_reel.py render \
     --plan /tmp/reel-work/edit-plan.json \
     --assets-dir /path/to/sources \
     --out /tmp/reel-work \
     --concurrency 2 \
     --freeze-dir /path/to/frozen-output
   ```
2. Read `/tmp/reel-work/qa-report.json` (confirm `"status": "PASS"` across all automated gates, listed under "The Checks of the Finished Video") and visually inspect the **1 single multi-frame preview PNG** (`/tmp/reel-work/qc/<name>-<8sha>-frames.png`, 3x2 for 6 frames or 3x3 for 7 to 9 frames). Done.

---

## Before vs After Breakdown

| Step | Per-Reel Custom Coding | Raw-to-Reel Engine |
|---|---|---|
| Probe, Whisper large-v3, 10 ms RMS, intake grid | Custom script + 3 to 4 turns | **100% deterministic code** (`probe-transcribe`) |
| Editorial cuts, shot rhythm, cards, captions, privacy boxes | Interleaved across 500+ lines of Python/TSX | **AI Turn 1**: one compact `edit-plan.json` |
| Piece-by-piece ffmpeg, HDR to SDR, crop, room-tone, -14 LUFS | Hand-coded spine builder (~220 lines) | **100% deterministic code** (`spine.py`) |
| Person-matte privacy blur behind speaker | Hand-coded blur script (~110 lines) | **100% deterministic code** (`privacy_blur.py` + `matte.swift`) |
| B-roll slow/scale/bt709 prep | Hand-coded loop per reel | **100% deterministic code** (`spine.py`) |
| Remotion composition (PiP, Reverse PiP, 3-Box Letterbox, Wipe, Cards, Captions, End CTA) | Hand-coded `Reel.tsx` (~800 lines per reel) | **100% locked template** (`template/src/Reel.tsx` via `--props`) |
| Post-render QA (ffprobe, bt709, faststart, ebur128, black/freeze, Whisper cut gaps, banned terms, 6-frame PNG, `chmod 444` freeze) | Hand-coded QA + sheet scripts (~240 lines) | **100% deterministic code** (`qa.py`) |
| Final visual sign-off | 10 to 20 frame checks across iterations | **AI Turn 2**: inspect `qa-report.json` + **1** 6-frame preview PNG |
| **Total AI effort per reel** | **~15 to 30 turns, ~1,400 lines of custom code** | **2 tiny turns, 0 lines of custom code** |

---

## CLI Reference

```bash
# 1. Probe and transcribe raw video
python3 raw_to_reel.py probe-transcribe --input <raw.mov> --out <workdir> [--language en] [--prompt "..."] [--frames 9]

# 1b. The short way: turn a short plan into the full one and check it (10 to 40 seconds, see SHORT-PLAN.md)
python3 raw_to_reel.py make-plan --short <workdir>/short.json [--plan <edit-plan.json>] [--skip-file-check]

# 2. Check the plan and every file it points to (seconds; needs numpy, Pillow and ffmpeg). --skip-file-check: on paper only
python3 raw_to_reel.py validate-plan --plan <edit-plan.json> [--assets-dir <dir>] [--skip-file-check]

# 2b. Optional fast preview sheet before full render (up to 12 frames at 540x960 tiles via Remotion stills)
python3 raw_to_reel.py preview-sheet --plan <edit-plan.json> --out <workdir> [--assets-dir <dir>] [--png <out.png>]

# 3. Deterministic render + automated QA + optional chmod 444 freeze
python3 raw_to_reel.py render --plan <edit-plan.json> --out <workdir> [--assets-dir <dir>] [--freeze-dir <dir>] [--concurrency 2] [--crf 18]

# 3b. Repeat only the check of the last render, after a change of the plan's qa settings
python3 raw_to_reel.py check-again --plan <edit-plan.json> --out <workdir> [--assets-dir <dir>] [--freeze-dir <dir>]
```

### Runtime Environment Variables (Zero Downloads at Render Time)

- `RAW_TO_REEL_PYTHON`: Path to a local Python venv binary (3.10 or newer) with the packages below installed (not needed if you invoke `raw_to_reel.py` directly with that venv's `python` binary, or place the venv at `.venv/` or `.cache/venv/` in the engine folder or at `~/.cache/raw-to-reel/venv/`). Started with a Python that cannot do the job, such as the 3.9 that comes with a Mac's developer tools, the script starts itself again with this one and says so in one line. Where there is none, it names what is missing and stops.
- `RAW_TO_REEL_NODE_MODULES`: Path to a pre-installed local Remotion `node_modules` directory (or place it at `<engine>/.cache/node_modules` or `~/.cache/raw-to-reel/node_modules`). On macOS it is cloned instantaneously via APFS copy-on-write (`cp -cR`); on Linux via reflink/symlink. Fresh external users can run `npm install` once inside `template/` using the pinned dependencies in `template/package.json`.
- `RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1`: Opt-in flag for fresh machines that have not yet cached the `faster-whisper large-v3` model locally. Defaults to `local_files_only=True` so normal runs never perform silent downloads. With the flag two models are fetched: `mobiuslabsgmbh/faster-whisper-large-v3-turbo` for the listening step (quicker; without it the step takes `large-v3`) and `large-v3` for the check of the finished video. Without the model `render` stops before it starts, not after.

### What Each Part Needs

| For | Needs |
|---|---|
| `validate-plan`, `preview-sheet` | Python 3.10 or newer with `numpy` and `Pillow`, `ffmpeg` (and Remotion for the sheet) |
| `probe-transcribe`, `render` | the same, and `faster-whisper` with the `large-v3` model |
| `still_screen` | also OpenCV (`opencv-python-headless`) |
| HDR clips, `privacy_blur`, looking for faces under large words | a Mac with `swiftc` |

What is missing is named before any work starts.

---

## Supported Shot Primitives (`shots[].kind`)

| `kind` | Description | Key fields |
|---|---|---|
| `talking` | Speaker full-frame with smooth punch-in/out and face-tracked pan | `scaleFrom`, `scaleTo`, `panX`, `panY` |
| `pip_speaker_over_broll` | Full-screen running B-roll with rounded white-bordered speaker PiP | `clip`, `zoomFrom`, `zoomTo`, `origin`, `hidePipAt`, `pipSide`, `pipTop` |
| `pip_broll_over_speaker` | Speaker full-frame with rounded running B-roll PiP window | `clip`, `scaleFrom`, `scaleTo`, `panX`, `panY`, `zoomFrom`, `zoomTo`, `pipSide` |
| `letterbox_3box` | Top running speaker, middle 2:1 cinematic band, bottom running B-roll, 6px white borders (zero black/blur boxes) | `clip` (middle), `clip2` (bottom), `zoomFrom`, `zoomTo`, `topEyeY`, `topScale` |
| `raw_vs_edited_wipe` | Optional Raw \| Edited vertical divider wipe (off by default) | `scaleFrom`, `scaleTo`, optional `rawClip`, `wipeRawLabel`, `wipeEditedLabel` |
| `broll_full` | Full-screen running B-roll with slow zoom | `clip`, `zoomFrom`, `zoomTo`, `origin` |
| `end_hold` | Smooth slow-zoom hold on speaker over room-tone tail (prevents freeze frames) | `scaleFrom`, `scaleTo`, `panX`, `panY` |

## The Plan Check

`validate-plan` is a rehearsal of the final check. It takes the pauses out, makes the sound and measures it, and then looks at:

- captions, `memory_points`, large words and the last card against `qa.safe_area` and the face; of `brand_logo` and `fact_cards` only the top edge;
- pages, captions and cards that nobody could see or read: behind the last card, in a pause that is taken out, too short;
- every clip against its place: long enough, not black, not standing still;
- the moment the last card comes up: no black picture between the footage and the card;
- faces under large words, with Apple Vision on a Mac;
- cuts, pauses, loudness and the end, by the same numbers as the final check.

For the finished video only that is left what nothing else can show: what Whisper hears in it, and that every picture was really drawn. With `--skip-file-check` no file is opened; the plan is checked on paper and the answer says so.

---

## Overlays, Pacing, Privacy, and Quality Gates

- **`overlay_mode`**: `"standard"` (default, allows top-strip `fact_cards` and `end_cta`) or `"clean_talking_head"` (for close-up talking heads: forbids top-strip `fact_cards` and top-strip `end_cta` over the speaker's head, defaults camera scale to `1.0` for natural framing).
- **`source.pause_tightening`**: When `enabled: true`, detects real speech onset/offset from the 10 ms audio waveform (using SNR-adaptive hysteresis that ignores detached breath inhales), trims outgoing tails (`target_tail_ms: 150`) and incoming lead-ins (`target_lead_ms: 70`), splits and tightens long intra-piece pauses (`max_internal_silence_ms: 300`), and remaps `shots`, `captions`, `fact_cards`, `face_track`, and `end_cta` automatically to stay frame-synced.
- **Equal-power audio crossfade**: `source.audio_polish.crossfade_ms` (default `20` ms) joins every cut and room-tone transition across symmetric handles with zero click and zero A/V drift.
- **`fact_cards`**: Warm cream editorial cards with `==highlighted==` syntax (or `highlights: []`). Safe `top` enforced to `280..470` (or `1018..1120` when inside a `letterbox_3box` shot); forbidden in top strip when `overlay_mode: "clean_talking_head"`.
- **`captions`**: 2 to 4 word kinetic captions with `==highlighted==` emphasis words; safe `caption_y` enforced to `1230..1420` (or up to `1520` when reframed below `memory_points` `top_band`), with optional `caption_scale` (`0.65..1.25`), `caption_weight` (`700 | 800 | 900`), `theme.captionColor` / `theme.highlight` (hex codes like `#FFE56B`), `caption_style` (only `"clean_text"`: bold text with a soft shadow and no box), `caption_emphasis_scale` (`1.0..1.45` to enlarge highlighted key words alongside the brand accent colour), and `caption_animation` (`"pop"` or `"calm"` for non-bouncy smooth fade).
- **`qa.safe_area` & `face_clearance`**: Optional Instagram Reels / YouTube Shorts safe-area and eyes-and-mouth clearance QA gate (`enabled`, `top_px`, `bottom_px`, `right_px`, `left_px`, plus optional `face_clearance: {eyebrow_y_min_px, min_eyebrow_gap_px, mouth_y_min_px, mouth_y_max_px, min_mouth_gap_px}`). `validate-plan` and `qa.py` measure the same things: captions (including enlarged key words), `memory_points`, large words and the last card; of `brand_logo` and `fact_cards` only the top edge. `face_clearance` needs its numbers: `mouth_y_max_px` for captions, with `memory_points` all three. Switched on without them, it fails.
- **`broll[]` focus-point cropping**: Supports `start_s`, `max_in_s`, `speed`, and `focus_x`/`focus_y` (`0.0..1.0`) so landscape or off-center real B-roll clips crop cleanly to `1080x1920` portrait around the chosen subject.
- **`brand_logo`**: Optional persistent small top-corner logo (`enabled`, `path`, `position: "top_left" | "top_right"`, `width: 60..540`, `top: 80..260`, `margin_x`, `opacity`, `border_radius`). Uses the real brand image/SVG file verbatim; never over face, hair, or forehead.
- **`memory_points`**: Optional persistent building bullet list (1 to 5 concise spoken points, calm non-bouncy reveal, newest highlighted and earlier points gently dimmed) that stays on screen until the end card. Supports `"overlay_plain"` (transparent plain white text with soft dark shadow directly over full-frame footage, no cards/bands/pills/badges, `bullet_style: "number" | "dot"`, `line_height`), `"top_band"` (dedicated brand band at top holding logo and list with reframed footage below via `band_height` and `video_shift_y`), and `"side_stack"`. Item timestamps remap automatically when `pause_tightening` is enabled.
- **`headline_panel`**: Large words straight on the picture instead of captions, for the shots `talking`, `broll_full` and `end_hold`. `pages` follow each other, each with `t0`, `t1`, a `box` and `words` that come up one by one (`"phrase"`) or a list with ticks (`"stack"`). `key` gives a word the accent colour, `tone` `"bad"` or `"good"` makes it red or green, `swap` puts another word in the place of the last one. Dark or white letters are chosen by the footage behind them. `logo` and `tag` (the line beside it) stay on the screen. **The face has to be known:** `face_box` in pixels of the footage, or `faceBox` in a shot, or `"faceBox": "none"` for a scene without one; no word may touch it. See `examples/large-words-plan.md`.
- **`still_screen`**: Takes the text off a screen behind the speaker and changes nothing else (`empty_at`: a second of the recording in which nobody stands in front of it; `text`: `[x0, y0, x1, y1]`). Only for a phone on a stand, with the same `crop` in every piece and without `privacy_blur`.
- **`end_cta`**: Drawn as soon as it is in the plan (`"enabled": false` switches it off). Supports three modes: `"top_card"` (legacy top strip, forbidden in `clean_talking_head`), `"lower_pill"` (low caption-zone CTA after the last caption ends), and `"end_card"` (full-screen branded end card starting after a short trimmed face tail, with `title`, `url`, optional `logo_path`, `bg_color`, `text_color`, `accent_color`, validated never to overlap captions). The full card has two looks: `"style": "light"` (default, comes up over the last picture in 0.2 s) and `"style": "dark"`, one plain colour with logo, `tagline` (`==key words==`, `\n` for a new line), `title`, `sub` and `url`, with `tagline_size`, `title_size` and `"button": false` for plain text with an arrow. Colours are hex codes like `#FAF1E4`.
- **`privacy_blur`** (macOS): Keep `enabled: false` unless private chats, names, numbers, or links actually appear on a background screen. When `enabled: true`, runs Apple Vision `matte.swift` (`.accurate` person segmentation) and normalized-convolution Gaussian blur strictly behind the person matte over `regions: [{x0, y0, x1, y1, feather}]`.
- **`pieces[].crop`**: Optional per-piece static rect or dynamic FFmpeg expression (`{x, y, w, h}`) to crop out old burned-in overlays cleanly.
- **`qa` silence, clip & end-tail gates**: Enforces no clipped outgoing or incoming words (`min_cut_gap_ms: 150`), no dead air above `max_cut_gap_ms` (default `350` ms) at cuts, reports/enforces `longest_silence_ms <= max_silence_ms` (default `350` ms) anywhere inside speech, and checks `min_end_hold_s` / optional `max_end_hold_s` (evaluating `face_tail_acoustic_s` separately when an `end_card` is present).
- **Pauses you want**: `pieces[].beat_ms` asks for a longer pause after a line, `pieces[].runs_on: true` marks a join inside a sentence (a slip was cut out), `pieces[].tail_fade_ms` fades out what is left after his last word.
- **`banned_terms`**: Enforced upfront in `validate-plan` (all on-screen text) AND post-render in `qa.py` (Whisper transcript of the final MP4).

## The Checks of the Finished Video

`qa-report.json` holds one line per check. A check that cannot see what it is there for says so and fails, it never passes.

| Check | What it looks at |
|---|---|
| `ffprobe_format_bt709_faststart_sync_gps` | size, codec, colour notes, fast start, sound and picture together, no place where it was filmed |
| `loudness_lufs_and_true_peak` | -16 to -12.5 LUFS, peaks under -1 dBFS |
| `blackdetect_zero`, `freezedetect_zero` | no black stretch, no picture that stands still (a full last card does, and may) |
| `cut_flashes_zero` | no cut whose first picture is much lighter or darker than the next ones |
| `single_dark_frames_zero` | no single frame that is much darker than both its neighbours |
| `whisper_cut_gaps_ge_min_ms`, `cut_dead_air_le_max_ms`, `internal_silences_le_max_ms` | no clipped word, no pause above the limit |
| `whisper_end_hold_ge_min_s` | enough time after the last word |
| `banned_terms_zero` | no banned term in what is said |
| `safe_area_bounds_pass` | with `qa.safe_area`: nothing outside the safe area |
| `face_clearance_pass` | always with large words, otherwise with the numbers of `face_clearance`: no word on the face |
| `caption_opacity_pass` | the letters of every caption are on the picture, in full strength after the fade-in |
| `headline_words_drawn_pass` | every large word is on the picture, in its place and its colour |
| `end_card_words_drawn_pass` | the words of the last card are on the picture, a full card has its own colour in every frame, and the dark one its words four times a second |

## Quick Validation Check (Sample Plan)

```bash
python3 raw_to_reel.py validate-plan --plan examples/sample-reel-plan.json --skip-file-check
```

`examples/large-words-plan.md` holds a second plan, with large words, `still_screen` and the dark last card.

## Tests

```bash
python3 -m unittest discover -s tests
```

They make their own small clips. Tests that need OpenCV, a Mac or the Remotion packages are left out where those are missing.
