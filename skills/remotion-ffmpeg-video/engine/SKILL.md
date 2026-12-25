---
name: raw-to-reel-engine
description: >-
  Turn raw talking-head footage and B-roll into a verified 1080x1920 vertical MP4 reel
  using one reusable JSON-driven CLI (raw_to_reel.py) and a locked Remotion template.
  One listening, one short plan, one preview, one render. Zero custom TSX or Python
  written per reel, local-only, never uploads, publishes, schedules, or spends money.
---

# Raw-to-Reel: the short way

One listening, one short plan, one preview, one render. Everything runs through `raw_to_reel.py`. You choose his takes, the words and the scenes; the engine does places, sizes, cuts, sound and checks. You need no engine code for this, and only one more file: `SHORT-PLAN.md`.
The engine is the folder this file lies in (`<engine>` below).

## His fixed rules

They hold for every video, also where the job card does not repeat them.

- **Colours are never changed** and nothing dark is laid over the picture. iPhone HDR goes through Apple's own converter, by itself.
- His face full frame and free: no cards, no bands, nothing over it.
- Our logo from the first second to the last card. It leaves a scene only if a face is under it and no other stretch of the clip helps.
- Words on the picture are his words. They may be left out, never changed: if he says "my agents run it", do not write "AI runs it". Only the two words of a hand trick are free.
- Every word on the second he says it, spelled as he says it. The one exception is the first page: all its words stand there at 0.0.
- Never join pieces into something he did not say. No word clipped.
- In an ad every word stays between y 285 and y 1248 and 65 px from the sides, and the last card stands for at least 4 seconds.
- No names of shops or their owners, nothing private and nothing of another offer that can be read.
- The place where it was filmed is taken out of the file.
- Real footage only. Nothing is installed, uploaded, published or scheduled.
- **Never loosen a limit to get a PASS.** What fails is mended in the cut.

## The steps

1. **Listen, once** (background, with a log). Look at the clips meanwhile and read `SHORT-PLAN.md`.
   ```bash
   caffeinate -i python3 <engine>/raw_to_reel.py probe-transcribe --input raw.mov --out work --language hi
   ```
   Read `work/lines.txt` (every stretch he speaks, its safe edges, every word with its second, which ones are second tries) and `work/lines-sheet.png` (a picture of each). The words are written as they sound: spell them his way (Roman letters). `intake.json` is not needed, and no second listening either: the times are measured at his voice.
2. **Choose.** The best take of each line: whole, clear, eyes on the camera. Usually the last try. What he says counts, not the script.
3. **Look once at full size** at one frame of him and one of each scene: anything private, or of another offer, that can be read behind him? Another clip or stretch is the quickest way out, then `blur_regions`, then `still_screen` (once: unreadable specks that stay at his outline are known, do not try other settings).
4. **Write `work/short.json`** and build it:
   ```bash
   python3 <engine>/raw_to_reel.py make-plan --short work/short.json
   ```
   It takes 10 to 40 seconds, prints what stands where and checks most of what can go wrong without a render: cuts into his voice, pauses, words on his face, clips too short. Mend all errors in one go in `short.json`, never in `edit-plan.json`.
5. **One preview** (background): `preview-sheet --plan work/edit-plan.json --out work`. The sheet shows every page of words, so one is enough. Look at it once: face free, words readable, scenes right, first picture strong, last card complete. Note everything, mend it in one go, run `make-plan` again. A second preview only if a scene or a place changed, not for a word.
6. **One render** (background, some minutes): `render --plan work/edit-plan.json --out work --freeze-dir final --concurrency 5`. Meanwhile listen to nothing again and start nothing heavy; write your answer.
7. **Finish.** `work/qa-report.json` says `"status": "PASS"` or names what failed. Look at `preview_png` once. A failed check: find its reason in the report, mend it in the cut, render again. `warnings` in the report: listen to those seconds once. The plan check has already judged every join by its sound, do not listen to joins again. Do not render again for taste.
   `check-again --plan work/edit-plan.json --out work --freeze-dir final` repeats only the check, for example with another hint for the listener (`qa.whisper_prompt`). It takes the untouched video of the last render and nothing else.
   While it runs, do not wait in many short steps: one wait until the log shows the result.

## So that it stays quick

- Start long commands in the background with a log and wait for their end, no chains of short `sleep`.
- Put pictures on one sheet instead of opening them one by one.
- Your own checks repeat nothing the engine has checked: format, loudness, pauses, clipped words, safe area, face, place data.

## Rules for the work

- Every new video effect goes into the engine, never into code written for one reel. If something is missing, write it down and find a way through the plan.
- Multi-machine rule: editing and rendering run on the MacBook, never on low-RAM production servers.
- No em-dashes or en-dashes in written output.

Captions instead of large words, blur behind him, other last cards, every setting and check: `REFERENCE.md`, only the part you need.
