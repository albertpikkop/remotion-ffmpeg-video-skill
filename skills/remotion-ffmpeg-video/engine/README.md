# Raw-to-Reel Engine (JSON-Driven, Zero Custom Code Per Reel)

Turn any raw talking-head video (`.mov`/`.mp4`) and B-roll clips into a verified 1080x1920 vertical MP4 using **one reusable CLI and one compact `edit-plan.json`**.

Zero custom TSX per reel. Zero custom Python per reel. Zero package downloads during renders.

---

## The 2-Turn AI Workflow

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
3. Author `edit-plan.json` (pieces, shots, fact cards, captions, end CTA, optional privacy blur boxes, banned terms) and run the `< 1s` dry-run validation:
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
2. Read `/tmp/reel-work/qa-report.json` (confirm `"status": "PASS"` across all automated gates: format/bt709/faststart/sync/GPS, loudness, blackdetect, freezedetect, cut clip check, cut dead air `<= 350 ms`, longest internal silence `<= 350 ms`, end hold, banned terms, and optional `safe_area_bounds_pass`) and visually inspect the **1 single multi-frame preview PNG** (`/tmp/reel-work/qc/<name>-<8sha>-frames.png`, 3x2 for 6 frames or 3x3 for 7 to 9 frames). Done.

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

# 2. Fast dry-run validation (< 1s, Python stdlib only)
python3 raw_to_reel.py validate-plan --plan <edit-plan.json> [--assets-dir <dir>] [--skip-file-check]

# 2b. Optional fast preview sheet before full render (up to 12 frames at 540x960 tiles via Remotion stills)
python3 raw_to_reel.py preview-sheet --plan <edit-plan.json> --out <workdir> [--assets-dir <dir>] [--png <out.png>]

# 3. Deterministic render + automated QA + optional chmod 444 freeze
python3 raw_to_reel.py render --plan <edit-plan.json> --out <workdir> [--assets-dir <dir>] [--freeze-dir <dir>] [--concurrency 2] [--crf 18]
```

### Runtime Environment Variables (Zero Downloads at Render Time)

- `RAW_TO_REEL_PYTHON`: Path to a local Python venv binary with `faster-whisper`, `numpy`, and `Pillow` installed (not needed if you invoke `raw_to_reel.py` directly with that venv's `python` binary, or place the venv at `.venv/` or `~/.cache/raw-to-reel/venv/`).
- `RAW_TO_REEL_NODE_MODULES`: Path to a pre-installed local Remotion `node_modules` directory (or place it at `<engine>/.cache/node_modules` or `~/.cache/raw-to-reel/node_modules`). On macOS it is cloned instantaneously via APFS copy-on-write (`cp -cR`); on Linux via reflink/symlink. Fresh external users can run `npm install` once inside `template/` using the pinned dependencies in `template/package.json`.
- `RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1`: Opt-in flag for fresh machines that have not yet cached the `faster-whisper large-v3` model locally. Defaults to `local_files_only=True` so normal runs never perform silent downloads.

---

## Supported Shot Primitives (`shots[].kind`)

| `kind` | Description | Key fields |
|---|---|---|
| `talking` | Speaker full-frame with smooth punch-in/out and face-tracked pan | `scaleFrom`, `scaleTo`, `panX`, `panY` |
| `pip_speaker_over_broll` | Full-screen running B-roll with rounded white-bordered speaker PiP | `clip`, `zoomFrom`, `zoomTo`, `origin`, `hidePipAt`, `pipSide`, `pipTop` |
| `pip_broll_over_speaker` | Speaker full-frame with rounded running B-roll PiP window | `clip`, `scaleFrom`, `scaleTo`, `panX`, `panY`, `zoomFrom`, `zoomTo`, `pipSide` |
| `letterbox_3box` | Top running speaker, middle 2:1 cinematic band, bottom running B-roll, 6px white borders (zero black/blur boxes) | `clip` (middle), `clip2` (bottom), `zoomFrom`, `zoomTo`, `topEyeY`, `topScale` |
| `raw_vs_edited_wipe` | Optional Raw \| Edited vertical divider wipe (off by default) | `scaleFrom`, `scaleTo`, optional `rawClip`, `wipeRawLabel`, `wipeEditedLabel` |
| `broll_full` | Full-screen running B-roll with slow zoom and bottom caption vignette | `clip`, `zoomFrom`, `zoomTo`, `origin` |
| `end_hold` | Smooth slow-zoom hold on speaker over room-tone tail (prevents freeze frames) | `scaleFrom`, `scaleTo`, `panX`, `panY` |

## Overlays, Pacing, Privacy, and Quality Gates

- **`overlay_mode`**: `"standard"` (default, allows top-strip `fact_cards` and `end_cta`) or `"clean_talking_head"` (for close-up talking heads: forbids top-strip `fact_cards` and top-strip `end_cta` over the speaker's head, defaults camera scale to `1.0` for natural framing).
- **`source.pause_tightening`**: When `enabled: true`, detects real speech onset/offset from the 10 ms audio waveform (using SNR-adaptive hysteresis that ignores detached breath inhales), trims outgoing tails (`target_tail_ms: 150`) and incoming lead-ins (`target_lead_ms: 70`), splits and tightens long intra-piece pauses (`max_internal_silence_ms: 300`), and remaps `shots`, `captions`, `fact_cards`, `face_track`, and `end_cta` automatically to stay frame-synced.
- **Equal-power audio crossfade**: `source.audio_polish.crossfade_ms` (default `20` ms) joins every cut and room-tone transition across symmetric handles with zero click and zero A/V drift.
- **`fact_cards`**: Warm cream editorial cards with `==highlighted==` syntax (or `highlights: []`). Safe `top` enforced to `280..470` (or `1018..1120` when inside a `letterbox_3box` shot); forbidden in top strip when `overlay_mode: "clean_talking_head"`.
- **`captions`**: 2 to 4 word kinetic captions with `==highlighted==` emphasis words; safe `caption_y` enforced to `1230..1420` (or up to `1520` when reframed below `memory_points` `top_band`), with optional `caption_scale` (`0.65..1.25`), `caption_weight` (`700 | 800 | 900`), `theme.captionColor` / `theme.highlight`, `caption_style` (`"pill"` default or `"clean_text"` for clean boxless bold text with dark shadow/outline), `caption_emphasis_scale` (`1.0..1.45` to enlarge highlighted key words alongside the brand accent colour), and `caption_animation` (`"pop"` or `"calm"` for non-bouncy smooth fade).
- **`qa.safe_area` & `face_clearance`**: Optional Instagram Reels / YouTube Shorts safe-area and eyes-and-mouth clearance QA gate (`enabled`, `top_px`, `bottom_px`, `right_px`, `left_px`, plus optional `face_clearance: {eyebrow_y_min_px, min_eyebrow_gap_px, mouth_y_min_px, mouth_y_max_px, min_mouth_gap_px}`). Enforced upfront in `validate-plan` and measured across all captions (including emphasized word scaling) and `memory_points` in `qa.py` (`safe_area_bounds_pass` + `face_clearance_pass`), while constraining caption right margin in `Reel.tsx` clear of right-side UI icons.
- **`broll[]` focus-point cropping**: Supports `start_s`, `max_in_s`, `speed`, and `focus_x`/`focus_y` (`0.0..1.0`) so landscape or off-center real B-roll clips crop cleanly to `1080x1920` portrait around the chosen subject.
- **`brand_logo`**: Optional persistent small top-corner logo (`enabled`, `path`, `position: "top_left" | "top_right"`, `width: 60..420`, `top: 80..260`, `margin_x`, `opacity`, `border_radius`). Uses the real brand image/SVG file verbatim; never over face, hair, or forehead.
- **`memory_points`**: Optional persistent building bullet list (1 to 5 concise spoken points, calm non-bouncy reveal, newest highlighted and earlier points gently dimmed) that stays on screen until the end card. Supports `"overlay_plain"` (transparent plain white text with soft dark shadow directly over full-frame footage, no cards/bands/pills/badges, `bullet_style: "number" | "dot"`, `line_height`), `"top_band"` (dedicated brand band at top holding logo and list with reframed footage below via `band_height` and `video_shift_y`), and `"side_stack"`. Item timestamps remap automatically when `pause_tightening` is enabled.
- **`end_cta`**: Supports three modes: `"top_card"` (legacy top strip, forbidden in `clean_talking_head`), `"lower_pill"` (low caption-zone CTA after the last caption ends), and `"end_card"` (full-screen branded end card starting after a short trimmed face tail, with `title`, `url`, optional `logo_path`, `bg_color`, `text_color`, `accent_color`, validated never to overlap captions).
- **`privacy_blur`** (macOS): Keep `enabled: false` unless private chats, names, numbers, or links actually appear on a background screen. When `enabled: true`, runs Apple Vision `matte.swift` (`.accurate` person segmentation) and normalized-convolution Gaussian blur strictly behind the person matte over `regions: [{x0, y0, x1, y1, feather}]`.
- **`pieces[].crop`**: Optional per-piece static rect or dynamic FFmpeg expression (`{x, y, w, h}`) to crop out old burned-in overlays cleanly.
- **`qa` silence, clip & end-tail gates**: Enforces no clipped outgoing or incoming words (`min_cut_gap_ms: 150`), no dead air above `max_cut_gap_ms` (default `350` ms) at cuts, reports/enforces `longest_silence_ms <= max_silence_ms` (default `350` ms) anywhere inside speech, and checks `min_end_hold_s` / optional `max_end_hold_s` (evaluating `face_tail_acoustic_s` separately when an `end_card` is present).
- **`banned_terms`**: Enforced upfront in `validate-plan` (all on-screen text) AND post-render in `qa.py` (Whisper transcript of the final MP4).

## Quick Validation Check (Sample Plan)

```bash
python3 raw_to_reel.py validate-plan --plan examples/sample-reel-plan.json --skip-file-check
```
