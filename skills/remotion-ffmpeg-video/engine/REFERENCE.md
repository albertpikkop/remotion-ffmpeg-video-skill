# Reference: the full plan, every part of it

Read only the part you need. The usual way is in SKILL.md, the short plan in SHORT-PLAN.md.

Never write per-reel spine builders, `Reel.tsx` compositions, blur scripts, or QA scripts from scratch.
Call `raw_to_reel.py` and express every editorial decision in `edit-plan.json`.
The engine (`<engine_dir>` below, with its `examples/`) lies beside this file.

## The Colour Rule

**The colours of a video are never changed, and nothing dark is laid over the picture: not on the speaker, not on a scene.**
No grade, no colour table, no sharpening, no dark top or bottom, no dimmed wall, no box behind captions, no shadow around cards and picture windows. A plan that asks for one of these is refused, a colour setting also where the engine would not read it (`broll[]`, `shots[]`, at the top).
Words stay readable through their own outline or soft shadow and through their place. Over the picture only letters and logos have such a shadow, and it stays within about 15 px of them.
iPhone HDR goes through Apple's own converter (`hdr_to_sdr.swift`) and nothing else, so HDR clips need a Mac with `swiftc`; any other machine refuses them. The file itself says whether it is HDR, no setting is needed.

## Rules That Never Bend

- Every new video effect or editing capability must be added directly into `raw_to_reel.py`, the locked Remotion template (`template/`), and this shared skill. Never write custom one-off Remotion or FFmpeg code per reel; always keep AI usage to the small `edit-plan.json` plan and one preview image check.
- Multi-machine rule: heavy video editing and rendering always run on the MacBook / local workstation, never on low-RAM production servers.
- Never run `npm install`, `pip install`, or `brew install` during a reel build. Reuse the machine's local Python venv (`RAW_TO_REEL_PYTHON`) and Remotion `node_modules` (`RAW_TO_REEL_NODE_MODULES` or `.cache/node_modules`). On a fresh machine that has not yet cached Whisper `large-v3`, opt in once via `RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1`.
- Never edit `template/src/Reel.tsx` per reel. All cuts, shots, cards, captions, privacy boxes, and CTAs live in `edit-plan.json`.
- Clean cuts and natural pacing: enable `source.pause_tightening` (`enabled: true`, default `target_tail_ms: 150`, `target_lead_ms: 70`, `max_internal_silence_ms: 300`) so outgoing tails, incoming lead-ins, and long pauses inside a piece are taken out by the real sound. Joins get a 20 ms crossfade with no click and no drift. Aim for a natural beat of 160 to 260 ms. A clipped word fails, and so does a pause above `350 ms`, at a cut or inside his speech. A pause you want is asked for with `pieces[].beat_ms`; where a slip was cut out of a sentence set `runs_on: true`. The end is set with `end_hold_s`, `qa.min_end_hold_s` and `qa.max_end_hold_s` (for example 0.4 s of his face, then the last card; in an ad that card stands for at least 4 s).
- Privacy blur only when needed: set `privacy_blur.enabled: false` unless private chats, names, numbers, or links actually appear on a background screen. Never blur a harmless background.
- Read every desk screen before the render: open one frame of each desk clip at full size. If a name, number, price or message on a monitor, laptop or wall TV can be read, blur that area (`broll[].privacy_blur` for screens behind the person, `broll[].blur_regions` for the rest) and look at the blurred frame again.
- Paid ads: set `"placement": "ad"`. Meta crops a 9:16 ad to 4:5 in the feed and covers the lower third in Reels and Stories, so every word sits between y 285 and y 1248 and 65 px in from the sides (`caption_y` 1040 to 1148, `memory_points.top` 300 or lower on the screen, `qa.safe_area` on with `top_px` 285, `bottom_px` 672 and 65 on both sides). The plan check measures captions, list, large words and the last card, and refuses what lies outside. Of `fact_cards` and `brand_logo` it knows only the top edge: look at those on the preview.
- Natural look: do not flip zoom/punch-in on every line. Use subtle moves only where the thought changes, real footage only (no AI images, doodles, or fake phone/chat screens), and voice at `-14 LUFS`.
- Keep `raw_vs_edited_wipe` off for client reels unless a before/after demo wipe is explicitly requested.
- Local render only: never upload, publish, schedule, or replace an existing frozen artifact.
- No em-dashes or en-dashes in written output.

## Words on the Picture: Captions or Large Words

Use one of the two, never both.

**Captions** (2 to 4 words at a time, below his chin):
- `"overlay_mode": "clean_talking_head"` keeps face and head clear: no fact cards and no CTA strip at the top. With `"standard"`, `fact_cards[].top` stays inside `280..470` (or `1018..1120` during `letterbox_3box`).
- `caption_y` inside `1230..1420` (up to `1520` with the `top_band` list), `caption_scale` `0.65..1.25`, `caption_weight` 700, 800 or 900. `==Key words==` take the colour `theme.highlight` and can be larger (`caption_emphasis_scale` `1.0..1.45`). `caption_animation: "calm"` fades without a bounce.
- There is one look, `caption_style: "clean_text"`: bold letters with a soft shadow, no box. Colours are hex codes like `#FFE56B`.
- Up to 5 takeaways that stay on the screen: `memory_points` (`items: [{t0, text}]`, `layout` `"overlay_plain"`, `"top_band"` or `"side_stack"`).
- `brand_logo`: the real logo file in a top corner (`position`, `width: 60..540`, `top: 80..260`, in an ad `300..460`), never over his face. Or leave it off and show the logo on the last card (`end_cta.logo_path`).

**Large words** (`headline_panel`): his words straight on the picture, beside him or at chest height. Leave `captions` and `fact_cards` empty, `memory_points` and `brand_logo` off, and use only the shots `talking`, `broll_full` and `end_hold`. A working plan: `examples/large-words-plan.md`.
- `pages`, one after the other, each with `t0`, `t1`, a `box` `[left, top, right, bottom]` and one of two kinds. `"phrase"`: `words: [{t, text}]`, each comes up at its `t`. `"stack"`: short `items: [{t, text, tick_t}]` under each other with a little box that is ticked at `tick_t` (`boxes: false` leaves the boxes out, `columns` 2 or 3 sets them side by side).
- `key: true` gives a word the accent colour, `tone: "bad"` red, `tone: "good"` green. `note` is a small line under the words. `swap` lets his hand knock or shoot the last word away and put another one in its place.
- Dark or white letters are chosen by the footage behind them; `ink` overrules it. Type is never smaller than `min_size` (54): a page that is too long is refused, split it.
- `logo` (`path`, `dark_path`, `box`) and `tag` (the line beside it, which may change with `parts`) stand there all the time. A shot with `"logoInk": "none"` hides both.
- **Where is his face?** Give `face_box` `[left, top, right, bottom]` in pixels of the footage, or `faceBox` in single shots. Without it the plan is refused, because nobody could keep the words off his mouth. A scene without a face says `"faceBox": "none"`. If you say nothing about a scene, a Mac looks for faces itself; another machine refuses.

## Scenes, Screens Behind Him, Last Card

- `broll[]`: real clips with `start_s`, `max_in_s`, `speed`, `focus_x`, `focus_y`, used by shots such as `broll_full` and cut on the end of a sentence. A clip has to last as long as its place.
- `still_screen` (`enabled`, `empty_at`, `text: [x0, y0, x1, y1]`): takes the text off a screen behind him and touches nothing else. Only for a phone on a stand: `empty_at` is a second of the recording in which nobody stands in front of that screen. Needs OpenCV, the same `crop` in every piece, and no `privacy_blur`.
- `privacy_blur`: blurs `regions` behind him, never him. Mac only.
- `end_cta` is drawn as soon as it is in the plan (`"enabled": false` switches it off). `mode`: `"end_card"` (a full card after his last words), `"lower_pill"` (low, after the last caption) or `"top_card"` (a strip at the top, never over a head; this is what you get without `mode`).
- The full card has two looks. `"style": "light"` is what you get without `style`; it comes up over his last picture in 0.2 s. `"style": "dark"` is one plain colour with logo, `tagline` (`==key words==`, `\n` for a new line), `title`, `sub` and `url`; `tagline_size` 28 to 120, `title_size` 60 to 160, `"button": false` for plain text with an arrow. Its colours (`bg_color`, `text_color`, `accent_color`) are hex codes like `#FAF1E4`.

## Turn 1: Intake and Editorial Plan

1. Run `probe-transcribe` on the raw talking-head video:
   ```bash
   python3 "<engine_dir>/raw_to_reel.py" probe-transcribe --input "<raw.mov>" --out "<workdir>" --prompt "<domain terms>"
   ```
2. Read `<workdir>/intake.json` and view `<workdir>/intake-grid.png` (one single image):
   - Select clean spoken pieces using `speech_islands`, `waveform_pauses_ge_300ms`, `cut_candidates_ge_150ms`, and `recommended_room_tone`.
   - Enable `source.pause_tightening`. Shots, captions, large words and cards move along with the cuts.
   - Choose captions or large words, and for captions the `overlay_mode`.
   - Spot any private background screens, license plates, or old overlays using the 200px `y` ruler ticks on `intake-grid.png` and set `privacy_blur.regions` (only if private content is visible) or `pieces[].crop` if needed. For large words, read his face box off the same ruler.
   - Write `<workdir>/edit-plan.json` (use `examples/sample-reel-plan.json` or `examples/large-words-plan.md` as the structural reference).
   - List forbidden competitor names, old numbers, or off-brand phrases in `banned_terms`.
3. Check the plan. It takes 10 to 20 seconds for a one-minute video:
   ```bash
   python3 "<engine_dir>/raw_to_reel.py" validate-plan --plan "<workdir>/edit-plan.json" --assets-dir "<sources_dir>"
   ```
   It is a rehearsal of the final check. The pauses are really taken out, the sound is really made and measured, captions, list, large words and the last card are measured against the safe area and his face, every clip against its place, faces are looked for under large words, and no black picture may stand between his last picture and the last card. Left for the finished video: what Whisper hears in it, and that every picture was really drawn.
   With `--skip-file-check` the plan is checked on paper only and says so.

## Turn 2: Deterministic Render, QA, and 1-Image Sign-Off

1. Optional fast preview before full render: `python3 "<engine_dir>/raw_to_reel.py" preview-sheet --plan "<workdir>/edit-plan.json" --out "<workdir>"` renders only `qa.preview_picks` (up to 12 frames at `540x960` tiles) into one large preview sheet PNG and checks safe area and face.
2. Run `render`:
   ```bash
   python3 "<engine_dir>/raw_to_reel.py" render --plan "<workdir>/edit-plan.json" --assets-dir "<sources_dir>" --out "<workdir>" --concurrency 2 --freeze-dir "<frozen_dir>"
   ```
3. Read `<workdir>/qa-report.json` and verify `"status": "PASS"`. A check that cannot see what it is there for says so and fails, it never passes. The checks:
   - always: format, bt709, faststart, sync and no GPS; loudness; no black stretch, no single dark frame (`single_dark_frames_zero`), no cut that begins with a flash (`cut_flashes_zero`), no frozen picture before the last card; no clipped word, no pause above the limit, end hold; no banned term in what he says.
   - `safe_area_bounds_pass` (with `qa.safe_area`): captions, list, large words and last card inside the safe area; of `brand_logo` and `fact_cards` only the top edge.
   - `face_clearance_pass`: always with large words. With captions only if you give the numbers of his face in `qa.safe_area.face_clearance` (`mouth_y_max_px`; with `memory_points` also `eyebrow_y_min_px` and `mouth_y_min_px`).
   - `caption_opacity_pass`: the letters of every caption are found on the picture, in full strength.
   - `headline_words_drawn_pass`: every large word is there, in its place and colour.
   - `end_card_words_drawn_pass`: the words of the last card are there, for as long as it stands. In an ad it stands for 4 seconds or more.
   - `warnings`: seconds in which his voice sounds and Whisper wrote nothing. Listen to them once.
4. View the single multi-frame preview PNG (`qa_report.preview_png`, up to 12 frames at `540x960` tiles via `qa.preview_picks`) to confirm sharp framing, clear eyes and mouth, readable words, and zero visual defects.
