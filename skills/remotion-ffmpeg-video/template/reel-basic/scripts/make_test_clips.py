#!/usr/bin/env python3
"""Make six stand-in phone clips in a folder of their own, for the render test.

    npm run smoke                                       (does it all in smoke-test/<date>, see smoke-test.mjs)
    python3 scripts/make_test_clips.py <empty folder>   (Mac, Linux)
    py -3 scripts\\make_test_clips.py <empty folder>    (Windows)

It never writes into the owner's raw folder and never replaces a file: it stops if the folder
is the project's raw folder or already holds any of the six names.

They look like a phone's files on purpose: upright 1080 by 1920 at 60 fps, one clip stored
sideways with a rotation flag (shot 2), one filmed landscape (shot 5, cropped by the prep),
half a second of silence before the first line, and a tone for a voice. Pictures are plain ffmpeg test patterns. To see which shot is which, set "guide": true
in reel.json for a test render.
Nothing here is real footage; never post these.
"""
import shutil
import subprocess
import sys
from pathlib import Path

SHOTS = [
    ("1", "mandelbrot=s=1080x1920:rate=30", "1 hook: the thing, close up", 4.5, 0.5),
    ("2", "testsrc2=s=1920x1080:rate=60", "2 you: face at the shop", 5, 0),
    ("3a", "cellauto=s=1080x1920:rate=60:rule=30", "3a proof, wide", 6, 0),
    ("3b", "life=s=1080x1920:rate=60:mold=10:ratio=0.4:death_color=#203040:life_color=#ffcc66", "3b proof, close", 6, 0),
    ("4", "gradients=s=1080x1920:rate=60:speed=0.02", "4 fact: price tag close up", 5, 0),
    ("5", "smptehdbars=s=1920x1080:rate=60", "5 next step: you or the QR", 5, 0),
]


def main():
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is not installed.")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    project_raw = (Path(__file__).resolve().parent.parent / "raw").resolve()
    if out.resolve() == project_raw:
        sys.exit("Not in raw: that folder is for the owner's own clips. Use npm run smoke, or give another folder.")
    taken = [out / f"{n}{ext}" for n, *_ in SHOTS for ext in (".mov", ".tmp.mov") if (out / f"{n}{ext}").exists()]
    if taken:
        sys.exit(f"Stopped: {', '.join(str(t) for t in taken)} already there. This script never replaces a file; use an empty folder.")
    out.mkdir(parents=True, exist_ok=True)
    for name, src, label, secs, quiet in SHOTS:
        # Shot 2 is filmed upright but stored sideways plus a rotation flag, the way many
        # phones save it. The prep step must turn it back.
        rotate = name == "2"
        if rotate:
            src = src.replace("1920x1080", "1080x1920")
        # No words are burned into the pictures: shot labels are a test-mode overlay in the
        # reel itself ("guide": true in reel.json), so they never reach a real render.
        vf = "transpose=2" if rotate else "null"
        voice = f"sine=frequency=220:duration={secs - quiet}:sample_rate=48000,volume=0.3"
        a = (f"anullsrc=r=48000:cl=mono,atrim=0:{quiet}[q];{voice}[s];[q][s]concat=n=2:v=0:a=1[a]"
             if quiet else f"{voice}[a]")
        target = out / f"{name}.mov"
        tmp = out / f"{name}.tmp.mov"
        # -n: ffmpeg itself also refuses to replace a file.
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-f", "lavfi", "-i", f"{src},format=yuv420p",
               "-filter_complex", f"[0:v]{vf}[v];{a}", "-map", "[v]", "-map", "[a]", "-t", str(secs),
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-c:a", "aac", "-b:a", "96k", str(tmp)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(r.stderr)
        if rotate:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-display_rotation", "-90",
                                "-i", str(tmp), "-c", "copy", str(target)], capture_output=True, text=True)
            if r.returncode != 0:
                sys.exit(r.stderr)
            tmp.unlink()
        else:
            tmp.rename(target)
        print(f"{target}  {secs}s  {label}")


if __name__ == "__main__":
    main()
