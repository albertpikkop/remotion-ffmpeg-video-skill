# Raw to Reel (advanced, after the class 2 reel)

A Remotion project that turns one raw talking-head phone video plus your own B-roll into a 30 to
50 second vertical reel: word-by-word captions, plain fact cards, a hook in 1.5 s, a change every
2 to 3 s, a call to action, and 3 or 4 editing effects you can see. The recipe, the rules and the
master prompt are in [`references/raw-to-reel.md`](../../references/raw-to-reel.md); this file is
how to run the code.

The example `edit.example.json` is made up: neutral words and clip names, no real footage.

## The four effects

| Effect | `type` in edit.json | What it shows |
|---|---|---|
| Raw vs edited | `wipe` | Your raw take of the same words (no grade, no captions), in sync, wiped into the finished frame. Labels "Raw" and "Edited". |
| Picture-in-picture | `pip` | Running B-roll full frame with you in a rounded window (`"window": "talk"`), or the other way round (`"window": "broll"`). |
| Letterbox | `letterbox` | One real shot as a 2:1 band with a slow push; the boxes above and below run real video, with thin white edges. |
| Punch-in | `punch` | A fast zoom into your face on a key word. |

Plus `talk` (you, with a slow zoom), `broll` (your footage, full frame) and `end` (the call to
action). `npm run check` refuses an edit that breaks a rule: a gap between shots (a black frame),
a still picture or an empty box, text outside y 270 to 1248, a card over your eyes or mouth, a
first word after 1.5 s, a shot over 3 s with nothing changing, an effect shorter than 1.5 s or
longer than 3 s, fewer than 3 kinds of effect, less than 0.5 s after the last word.

## Set up once

Do the class 2 reel first (`template/reel-basic`): its `npm run setup` installs the render
browser and the on-laptop speech-to-text this project reuses. Then:

1. Copy this folder next to it, as `my-business/raw-to-reel` (so `../reel` is the class 2 reel).
   Leave out `node_modules`, `out`, `raw`, `work` and `frozen` if they are there.
2. Copy the font: `public/fonts/Inter-ExtraBold.ttf` from the reel template into `public/fonts/`.
3. `npm install`. The first time it downloads about 650 MB of packages: ask before running it.
4. `npm test` checks the rules code. It needs no footage.
5. `npm run smoke` is the render test, with no footage: it makes stand-in clips (test patterns and a tone) in a new
   folder `smoke-test/<date>-<time>`, checks the example edit, renders its 31.5 s (not yet timed on a laptop), and checks the file (h264, 1080 by 1920,
   30 fps, length, full decode). It never touches your `raw`, `public` or `edit.json`, and its file is never posted.
   `npm run smoke -- --no-render` makes and checks only. It needs the render browser (here or in `../reel`) and the Inter font.

Optional, macOS only, for blurring a screen behind you: Swift comes with Xcode's command line
tools (`xcode-select --install`, if `swift --version` fails), and the blur needs
`python3 -m pip install numpy opencv-python` (about 60 MB). Ask before installing either.

## Make the reel

1. **Footage.** Put the raw talking-head video in `raw/` and your B-roll in `public/clips/`, all
   prepared to 1080x1920, 30 fps (the class 2 `npm run prep` does it). Only your own real footage:
   no stock, no generated pictures, no stills in a box.
2. **Pick the takes.** Write `plan.json`: the pieces of the raw video to keep, in order
   (`{"fps": 30, "pieces": [{"source": "raw/take.mp4", "in": 1.2, "out": 3.85}]}`). Every piece ends
   at least 150 ms after its last word. Check that before building:
   `python3 tools/outpoints.py plan.json`.
3. **Build the spine:** `python3 tools/build_spine.py plan.json public/spine.mp4`. It also writes
   `public/spine.mp4.cuts.json`, the time of every join.
4. **A screen behind you?** (macOS) `swift tools/mac/matte.swift public/spine.mp4 work/spine.matte`,
   then `python3 tools/mac/blur_screen.py public/spine.mp4 work/spine.matte public/spine-blurred.mp4 --screen "x,y x,y x,y x,y"`
   with the screen's four corners, and use the blurred file as `spine`. Look at 1:1 crops of the
   screen every 0.5 s: nothing may be readable, and there must be no halo round you.
5. **Words:** `node scripts/words.mjs public/spine.mp4 words.json` (uses `../reel/whisper`; add
   `--english` for English-only speech). Correct every word to what was said, mark key words with
   `"key": true`, and put them in `edit.json` as `words`.
6. **The edit:** copy `edit.example.json` to `edit.json` and fill in the shots, cards and `cta`.
   For the wipe, cut the raw take of the same words with the same plan tool (one piece, no grade),
   so it runs in sync. `npm run studio` previews; `npm run check` must say `PASS`.
7. **Render:** `npm run render`. It checks first, then renders to a new file `out/reel-<date>.mp4`.
   Nothing is written over. It uses the browser already installed here or in `../reel`.

## Check the render itself

The render is the proof, not the plan. On the rendered file:

1. `node scripts/words.mjs out/reel-<date>.mp4 out/heard-<date>.json`, then
   `python3 tools/cutcheck.py out/reel-<date>.mp4 --cuts public/spine.mp4.cuts.json --words out/heard-<date>.json`.
   Every join `PASS`: no word cut, at least 150 ms after the last word, the voice died away; and
   at least 0.5 s after the last word. Read the heard words against what you said: nothing dropped.
2. Black and frozen frames: `ffmpeg -i out/reel-<date>.mp4 -vf "blackdetect=d=0.1,freezedetect=d=0.5" -an -f null -`
   prints nothing.
3. Loudness: `ffmpeg -i out/reel-<date>.mp4 -af loudnorm=I=-14:TP=-1:print_format=summary -f null -`
   shows about -14 LUFS integrated and a true peak under -1 dBTP. If not, make a louder or quieter
   spine with `ffmpeg -i public/spine.mp4 -c:v copy -af loudnorm=I=-14:TP=-1.5 -c:a aac -b:a 192k public/spine-loud.mp4`,
   point `spine` at it and render again.
4. `python3 tools/sheets.py out/reel-<date>.mp4 out/sheets-<date>` and look at every sheet; then
   each effect moment every 0.25 s at full size (`--step 0.25 --from <s> --to <s>`), eyes and mouth
   included.
5. A cold look: a separate agent, or a person who did not make it, gets only the file, the frames
   and the rules, never your reasoning, and says PASS or a fix list. Fix in one round, then a fresh look.
6. Freeze what you will publish: `python3 tools/freeze.py out/reel-<date>.mp4 frozen`. Publish only
   that file, with that hash. A new render is a new file and needs a new look.

## Tested

Tested on an Apple silicon Mac with synthetic clips (test patterns and tones, no real footage):
the rules (`npm test`), the tools (`python3 tools/test_tools.py`), a 31.5 s render of the example in
about a minute, and the matte and blur on a test clip. Not yet tried on Windows or with real
owner footage. The matte and blur are macOS only.
