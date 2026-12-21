# Raw to Reel

The script-first recipe for turning one raw talking-head phone video plus your own B-roll into a
verified 30 to 50 second vertical 1080x1920 reel or ad on your own MacBook or local workstation
(never on low-RAM production servers).

The single standard engine lives in this skill's `engine/` folder (`engine/raw_to_reel.py` +
locked `engine/template/`; see [`engine/README.md`](../engine/README.md)):

- **2 tiny AI turns, zero custom code per reel:** Turn 1 runs `probe-transcribe`, writes one
  compact `edit-plan.json` (reference: `engine/examples/sample-reel-plan.json`), and validates it
  in `< 1 s` with `validate-plan`. Turn 2 runs `render` (deterministic A-roll spine with waveform
  pause tightening and equal-power crossfade, optional macOS Apple Vision privacy blur, B-roll
  prep, locked Remotion template, bt709 mux, 9-gate automated QA, and `chmod 444` freeze) and
  verifies `qa-report.json` + 1 single 6-frame preview PNG.
- **Upgrade the shared engine, never fork per reel:** Any new effect or editing capability goes
  into `engine/raw_to_reel.py` and `engine/template/`, never one-off TSX or Python per reel.
- **Learning reference:** `template/raw-to-reel` remains included for students inspecting the
  standalone starter components; production reels always use `engine/raw_to_reel.py`.

- **Common name:** a talking-head retention edit with real B-roll and kinetic captions.
- **What makes it different:** real footage runs in every box, every cut sits in verified silence
  (`>= 150 ms`), and the rendered MP4 itself is verified end to end.

## The look

- **Hook in 1.5 s.** You are speaking by 1.5 s, and the first words say who it is for or what
  it is.
- **Captions on every word.** 2 to 4 words at a time, the word being said lit up, key words in
  the accent colour. Each caption stays until its words end.
- **Plain fact cards (only when framing allows).** Only facts you can prove: a place, a date, a
  number with its source. On a close-up talking-head reel, set `"overlay_mode": "clean_talking_head"`
  so no cards sit over the speaker's head or forehead; keep face and head clear, and keep captions
  low below the chin and never over the mouth.
- **Natural camera movement.** Do not flip punch-in zoom on every line. Use subtle moves only
  where the thought changes, clean grade, and voice at -14 LUFS.
- **Clean cuts with no dead air.** Trim outgoing tails, incoming lead-ins, and long intra-piece
  reading pauses from the real audio waveform (`source.pause_tightening.enabled: true`) and join
  audio with a short centered equal-power crossfade (`crossfade_ms: 20`). Aim for a natural 160
  to 260 ms beat; QA fails on any clipped word (`< 150 ms`) or dead air above `350 ms` at a cut
  or anywhere inside speech.
- **3 or 4 effects**, each 1.5 to 3 s, each where your words fit it:
  - **Raw vs edited:** a wipe from the ungraded raw take of the same words, in sync, into the
    finished frame, with the sides labelled "Raw" and "Edited".
  - **Picture-in-picture:** running B-roll from your own work with you in a rounded window, or
    the other way round.
  - **Letterbox:** one real shot as a cinematic band with a slow push, real video running in the
    boxes above and below, thin edges between.
  - **Punch-in:** a zoom on a key word.
- **End card:** the call to action, with at least 0.5 s after the last word.

## The lessons (each one cost a round of fixes)

1. **Real footage only.** Your own camera, your own place. No stock, no generated pictures, no
   3D, no icons or doodles, no made-up phone or chat screens. Viewers spot them, and they make a
   true story look fake.
2. **No black or blank boxes.** Every box runs real video: never black, a flat colour, a slate or
   a blurred copy of the same shot. A still photo in a box reads as a gap too; use video.
3. **Never cut a sentence.** Every piece ends at least 150 ms after its last word, never inside a
   word, and no piece starts mid-word. The last line has at least 0.5 s after it. Cut piece by
   piece (one FFmpeg per piece, the seek before the input), then join; never one filter graph
   that trims many pieces of one source.
4. **Blur only private screens behind you.** Keep `privacy_blur.enabled: false` on clean
   backgrounds. Only blur when a chat, link, phone number, or personal name is actually visible
   on a monitor behind you: make a person matte and blur every private screen wherever the matte
   says "not person" so nothing private is readable at 1:1 or 2x zoom, with no halo and no
   flicker while you, your hair, and your hands stay sharp. Never enlarge a screen area. If you
   cannot cover it, crop it out.
5. **Text inside the safe area.** On 1080x1920, all text between y 270 and y 1248, so the app's
   own buttons and caption never cover it. Key content also inside the centre 1080x1350, for
   the 4:5 feed crop.
6. **Check the render itself.** The plan is not the proof. Transcribe the rendered file with
   word times, make a table of every cut (last word, its end, the cut, the gap) and fix any gap
   under 150 ms. No black or frozen frames. Loudness about -14 LUFS, true peak under -1 dBTP.
   Look at contact sheets every 0.5 s, at each effect frame by frame, and at 1:1 crops of every
   screen area.
7. **A separate cold look before publishing.** Someone (an agent or a person) who did not make
   it gets only the file, the frames and these rules, never the reasoning, and says PASS or a fix
   list. Fix in one round, then a fresh look. The maker always reads their own work as right.
8. **Freeze the final by its hash.** Copy it to `<name>-<first 8 of its SHA-256>.mp4`, read-only.
   The file the owner watched is the file that is published. A new render is a new file and
   needs a new look.
9. **When something needed is missing, stop and say so.** No usable footage, a take that does
   not match the words: report it. Never invent a substitute.

## The master prompt

Copy it, fill in every `<...>`, and give it to one agent on your own laptop. It is one complete
spec, not a chain of fixes.

```
# <Name of the reel>: edit my raw recording into a <30 to 50> s vertical reel (Raw to Reel)

Use the remotion-ffmpeg-video skill with engine/raw_to_reel.py (2-turn JSON workflow, zero
custom Remotion or FFmpeg code per reel). Work on this laptop or local workstation only, never on
a low-RAM server. Ask me before any download or install. Publish nothing and spend nothing.

## Why
<Who it is for, and the one thing they should do after watching.>

## Facts you may show (nothing beyond them)
<Place, dates, prices exactly as written on my own page, proof numbers with their source.>

## Footage (read only; never change or delete these files)
- Raw talking head: <path>. <Phone, portrait or landscape, fps.>
- My own B-roll: <paths, one line each: what it shows>.
- What I meant to say: <the script, or "no script">. Captions follow the words I actually said.

## Cut
- Pick the best take of each line. Cut the pauses, keep the energy.
- Every sentence finishes before a cut: the out-point at least 150 ms after its last word,
  never inside a word; never start a piece mid-word. At least 0.5 s after the last line.
- Run tools/outpoints.py on the plan before building the spine with tools/build_spine.py.

## Look
- Hook by 1.5 s. Captions on every word, 2 to 4 at a time, key words highlighted.
- Plain fact cards, shot by shot, never over my eyes or mouth.
- A change every 2 to 3 s. End card: <the call to action, word for word>.

## Effects (3 or 4 moments, 1.5 to 3 s each, where my words fit)
- Raw vs edited: wipe from my raw take of the same words, in sync, labelled Raw and Edited.
- Picture-in-picture: <which B-roll> running, with me in a rounded window (or the other way).
- Letterbox: <which shot> as a band with a slow push; real video in the boxes above and below.
- Optional: a punch-in on <key word>.
- Never a still photo, a black or blank box, a slate or a blur fill.

## Privacy
- <Is there a screen behind me? Where?> Blur it in every shot with the person matte
  (macOS: tools/mac/matte.swift, then tools/mac/blur_screen.py). Nothing readable at 1:1 or 2x.
- Crop out any text burned into a B-roll clip. No other people's faces unless they agreed.

## Format
- 1080x1920, 30 fps, H.264, AAC 48 kHz. Loudness -14 LUFS, true peak under -1 dBTP.
- All text inside y 270 to 1248; key content inside the centre 1080x1350.

## Checks, on the rendered file itself
- npm run check must PASS before rendering.
- Transcribe the render (scripts/words.mjs) and run tools/cutcheck.py: every cut PASS,
  nothing I said dropped.
- blackdetect and freezedetect find nothing. Loudness as above.
- Contact sheets every 0.5 s (tools/sheets.py): look at every one. Each effect every 0.25 s
  at full size. 1:1 crops of every screen area every 0.5 s.
- A cold look by a separate agent that gets only the file, the frames and these rules.
  PASS or a fix list; fix in one round, then a fresh look.

## Output
- Freeze the final with tools/freeze.py and give me its path and SHA-256.
- 4 to 6 labelled effect frames and the cut table.
- In plain words: each effect, the second it starts and the footage it uses; the cold look's
  verdict and what changed after it; anything you could not do.
```

## After the agent reports

1. Look at every effect moment and every screen crop at 1:1 yourself.
2. Watch the frozen file start to end, with sound. Only that exact file, with that hash, is
   published, and only after you said yes. Rendering is never permission to publish or spend.
