# Reel template (Basic course, class 2)

A ready Remotion project, tested on Linux only (see Not yet tested). It turns an owner's phone clips and a short script into one
vertical reel under 30 seconds. The owner's AI fills in `reel.json`; it does not write video
code in class.

[Sample render](preview/sample-reel.mp4) (small copy, made from the stand-in test clips) and
[sample cover](preview/sample-cover.jpg). The business, prices and words in the sample are made up.

## What every reel gets
| Class 2 rule | What the template does |
|---|---|
| Opening line and picture by 1.5 s | Shot 1's line is on screen, full size, from the first frame. The check fails if speaking starts after 0.4 s and tells you the `from` to set. |
| Every word on screen, key words in colour | Word-timed captions, up to 4 words and 20 letters a page, broken at phrase ends: never across a comma, not after "a", "for", "every", "har", "apni", "hamari", and no page starting with "se", "ko", "ke liye" and the like. Pages never split a number from its word ("Rs 500", "6 by 3"). On every text block, numbers and short words stay with their neighbour, lines wrap evenly, and text shrinks to fit; the check fails a line holding only a short word. A short hook, caption page, end card or cover sits on as few lines as it can (shrinking at most to 75 to 80%). Punjabi linking words ("de", "vich", "naal") and light verbs ("karna") stay with the word before them, "square feet" stays whole, and an adjective such as "achha" goes with its noun. Words in `*stars*` are yellow. The check fails a line that cannot be broken well and asks for a comma or a rewording. |
| One or two fact cards | `facts` on a shot become yellow sticky notes that pop on. |
| A change every 2 to 3 s | A cut, or a punch-in at least every 2.4 s inside a shot. The check measures it. |
| Ends with what to do | A 2.5 s end card after the last shot: the `cta` text large on a solid background, a yellow line under it. Nothing else is on screen then. |
| Cover | `npm run cover` makes a JPG from one clip frame and 3 to 6 words. |
| Text never overlaps | The check places every text layer (hook, captions, fact cards, end card) in time and on the frame, and fails any two that meet. |
| Small enough to post from a phone | H.264 at CRF 21 capped at 4 Mbit/s, AAC 128k, faststart. `npm run render` runs the check first, then renders to a new name of its own and checks it with `verify-render.mjs`: under 15 MB, 1080 by 1920, 30 fps, under 30 s, index at the front, and the whole file decodes with every frame there. |
| The last good reel is never lost | Each render writes to its own `out/reel.new-<date>-<id>.mp4`. Only a new reel that passed becomes `out/reel.mp4`, in one rename, one render at a time; the one before is kept as `out/reel-<date>-<time>.mp4`. A failed render or a failed replacement leaves the last good one where it was. If the rename is refused (on Windows, usually because `out/reel.mp4` is open in a player), the old reel stays and the message says where the new, checked file is. The cover works the same way, after the same check, and is decoded too. Review stills go to a new folder each run. Nothing in `out` is deleted or written over. |

**Test mode.** `"guide": true` in `reel.json` puts a small cyan label on every shot (shot number,
clip, time in the clip) for checking the order. The check fails while it is on, so it never
reaches a real render. The test clips themselves carry no words.

## Set up once per laptop (before class 2)
Needs Node, FFmpeg and Python 3 (facilitator sheet, steps 2 and 6). On Windows, an x64 laptop: the render browser
Remotion 4.0 installs has no build for Windows on ARM (Snapdragon laptops), so those cannot render with this template.

1. Copy this folder to `my-business/reel`. Leave out `node_modules`, `out`, `raw`, `smoke-test` and `whisper` if they are there.
2. In `my-business/reel`: `npm install`, then `npm run setup`. Setup installs only; it needs no clips. It downloads
   the render browser (a 108 MB download on Linux, 112 MB on an Intel Mac, 147 MB on an Apple silicon Mac,
   137 MB on Windows; about 250 MB once unpacked), then builds whisper.cpp and downloads the 490 MB
   speech-to-text model ("small") into `reel/whisper`. Plan for about 650 MB of downloads in all; `npm install` adds about 650 MB more on disk.
   Not yet tried on a Mac: there it should need Apple's command line tools (`xcode-select --install`) and `git`.
   Windows (also not yet tried) gets a ready-made build. Render, cover and stills use only the browser setup installed and never
   download one: without it they stop and say to run `npm run setup`.
3. Render test with no footage: `npm run smoke`. It works in a new folder of its own,
   `smoke-test/<date>-<time>`: it makes 6 stand-in clips there, prepares them, runs the check, renders and
   verifies the reel, and makes the cover. It never reads or writes `raw`, `public/clips`, `reel.json` or `out`.
   Write down the render minutes it prints. The `smoke-test` folder holds only stand-in clips: never post them,
   and delete that folder whenever you like.

## In class (the owner's AI runs these; the owner checks)
1. Put the phone clips in `reel/raw`, named `1`, `2`, `3a`, `3b`, `4`, `5` (any video type).
2. Prepare them: `npm run prep` (it uses `py -3` on Windows, `python3` elsewhere).
   It makes every clip 1080 by 1920, 30 fps, upright, normal colour, removes location data, and
   says if a clip was landscape. The originals are not changed. Two clips that would make the same
   file (`3a.mov` and `3a.mp4`) stop it before anything is made: rename one.
3. Captions: `npm run transcribe`. The default is **Hinglish**: Hindi and English words, written in
   Roman letters (`Hum har cover aapke size ka stitch karte hain`). For an owner who speaks only English,
   add `--english`. Hindi in Devanagari is not offered: the template's font cannot draw it.
4. Fill `reel.json`: per shot the clip, `from`, `seconds`, `facts` on the fact shot, then `cta` and `cover`.
5. **Fix the lines** (about 10 minutes): `npm run lines` writes what was heard next to each shot as `heard`
   (an empty `line` gets it as a first draft). The owner's AI then corrects every `line`: the words exactly
   as the owner said them, in Roman letters, never translated into English; names, prices and places
   fixed; 1 or 2 `*key*` words. The owner reads each line. The line is what shows; the speech-to-text only
   gives the timing. The check compares each line with what was heard only roughly (about half the words,
   matched loosely), to catch an English translation or a line from the wrong shot; if the owner confirms
   such a line is right, add `"said": true` to that shot. Passing it says nothing about spelling, and a shot
   where nothing was heard is not compared at all (the check prints a NOTE): **the owner reads every line.**
   Keep a Hinglish hook to 3 or 4 words: six took 2.3 to 2.7 s to say and failed the 1.5 s rule.
6. `npm run check`. Fix every `FAIL` it prints, then run it again.
7. Optional: `npm run stills` writes review frames to a new folder, `out/stills/<date>-<time>`, in about 1.5 minutes.
8. `npm run render` runs the check, renders, checks the file can be posted and decodes all of it, and only then
   makes it `out/reel.mp4` (the one before is kept with its date). `npm run cover` runs the same check and makes
   `out/cover.jpg` the same way.
9. Check the file with the skill's audit: `python3 "<skill folder>/scripts/media_audit.py" out/reel.mp4 --decode --sha256`
   (Windows: `py -3 "<skill folder>\scripts\media_audit.py" out\reel.mp4 --decode --sha256`).
   Then the owner plays it to the end.

Every change after the render means another render: collect the changes into one message.

## Measured on our Lenovo (Linux), limited to 2 GB memory and 4 threads
The sample: 6 stand-in clips (21.5 s) and the 2.5 s end card, captions, 2 fact cards. Each step ran
alone under `systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0` and `taskset -c 0-3`,
from a fresh copy of these files.

| Step | Time | Memory used |
|---|---|---|
| `npm ci` | 11 s | 0.5 GB |
| Render browser download (first part of `npm run setup`) | 38 s | 0.1 GB |
| Prepare 6 clips (`prep_clips.py`) | 22 to 39 s | 0.4 GB |
| `npm run check`, `npm test` | under 1 s | |
| Review stills, 11 frames | 27 s to 1 min 30 s | 0.6 GB |
| **Render 24 s** | **1 min 53 s** for the kept sample (8.6 MB); 1 min 36 s to 3 min 6 s over earlier runs; the first run after install is the slowest | 1.1 to 1.3 GB |
| Cover | 17 to 33 s | 0.7 GB |
| Speech-to-text, first run (build whisper.cpp, then the 490 MB small model) | about 6 min plus the download | under 2 GB |
| Speech-to-text after that, Hinglish mode | 8 to 30 s per 15 s clip (machine at load 30) | 1.0 GB |

The kept sample was rendered while other jobs kept the machine at a load of 35 to 39.
Quality against a near-lossless render of the same reel (SSIM, 1.0 is identical): 0.94 overall,
0.98 to 1.0 on ordinary shots and text, 0.73 to 0.91 on the two random-noise test patterns, which
are the worst case for any encoder. Text stays sharp on all of them.

`npm run smoke` on 17 Dec 2026 under the same limits: 26 s for the stand-in clips, 31 s to prepare,
1 min 37 s to check, render and verify (9.4 MB), 9 s for the cover. The run before it was stopped by the
2 GB limit at frame 56 of 720: Chrome, the encoder and Remotion together reached 2.1 GB, counting
Chrome's shared memory. So 2 GB is the edge for this render; an 8 GB laptop has room, and the
concurrency setting below is the fix if a laptop runs out. A 21.9 s reel from phone footage was also stopped at frame 65 at concurrency 2 under
2 GB, then rendered at concurrency 1 in 63 s.

An owner's laptop has not been timed and may be slower. Concurrency is set by the kit, not after a failure: `remotion.config.ts` uses 1 frame at a time under 12 GB of memory and 2 above, and `render.mjs` passes nothing of its own. A facilitator can fix it for one machine with the environment variable `GT_RENDER_CONCURRENCY` (a whole number from 1 to 8).

## Not yet tested
- On a Mac or a Windows laptop. Only on Linux.
- With real human Hinglish speech at scale, or iPhone HDR clips. Speech-to-text was scored only on
  3 synthetic Hinglish clips (two Piper voices, 15 sentences, 114 words): there the default mode got 75% of words
  spelled exactly and 88% close (karthe for karte); the old default, which translated into English, got
  24% on the same scoring. Those numbers hold for those synthetic clips only. One real phone clip of
  Hinglish and Punjabi speech was tried, unscored: several words differed between settings. Real speech from a phone, with shop noise, will be worse. English mode and the
  default both wrote whisper.cpp's English sample word for word. Also tried on test tones (no words heard). The HDR fix in `prep_clips.py`
  ran only in code review, not on a real HDR file.
- Posting the file to Instagram or Facebook.

## Files
| File | What it is |
|---|---|
| `reel.json` | The owner's reel: shots, lines, facts, call to action, cover. The only file the owner's AI edits. |
| `src/` | The video: `Reel.tsx` (the reel), `Cover.tsx`, `timeline.mjs` (the timing rules the check uses too). |
| `scripts/prep_clips.py` | FFmpeg clip preparation (`npm run prep`). |
| `scripts/render.mjs` | `npm run render` and `npm run cover`: check, render to a new name, verify, keep the old one dated. |
| `scripts/browser.mjs`, `scripts/keep.mjs`, `scripts/decode.mjs` | The installed render browser (never a download); keeping the last good file (own candidate names, a lock, one rename); decoding a whole file. |
| `scripts/smoke-test.mjs` | `npm run smoke`: the render test in its own `smoke-test` folder, with `smoke-reel.json`. |
| `scripts/py.mjs` | Runs a Python script with `py -3` on Windows, `python3` elsewhere. |
| `scripts/transcribe.mjs` | On-laptop speech-to-text into `public/captions/index.json` (Hinglish by default, `--english`). |
| `scripts/heard-lines.mjs` | `npm run lines`: what was heard, next to each line in `reel.json`. |
| `scripts/check-reel.mjs` | The five class-2 rules, checked before the render. |
| `scripts/stills.mjs` | Review frames. |
| `scripts/verify-render.mjs` | After the render: size, format, faststart. |
| `scripts/test-timeline.mjs`, `scripts/test-safety.mjs` | Unit tests (`npm test`): timing, caption and overlap rules; never replacing the owner's files. |
| `scripts/make_test_clips.py` | Stand-in clips for the render test, into an empty folder only. |
| `public/fonts` | Inter ExtraBold, SIL Open Font License (`Inter-OFL.txt`). |

Remotion has its own licence terms: read them at https://www.remotion.dev/docs/license before using it
for a business.
