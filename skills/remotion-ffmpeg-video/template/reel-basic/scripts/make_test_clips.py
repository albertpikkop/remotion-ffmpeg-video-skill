#!/usr/bin/env python3
"""Make six stand-in phone clips in raw/ for the render test, when no real footage is at hand.

    python3 scripts/make_test_clips.py         (Mac, Linux)
    py -3 scripts\\make_test_clips.py          (Windows)

They look like a phone's files on purpose: upright 1080 by 1920 at 60 fps, one clip stored
sideways with a rotation flag (shot 2), one filmed landscape (shot 5, cropped by the prep),
half a second of silence before the first line, and a tone for a voice. Pictures are ffmpeg test patterns with the shot's name on them.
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
    out = Path("raw")
    out.mkdir(exist_ok=True)
    for name, src, label, secs, quiet in SHOTS:
        # Shot 2 is filmed upright but stored sideways plus a rotation flag, the way many
        # phones save it. The prep step must turn it back.
        rotate = name == "2"
        if rotate:
            src = src.replace("1920x1080", "1080x1920")
        text = label.replace(":", "\\:")
        vf = (f"drawtext=text='{text}':fontcolor=white:fontsize=60:box=1:boxcolor=black@0.6:boxborderw=24:"
              "x=(w-text_w)/2:y=h*0.42,"
              "drawtext=text='TEST CLIP %{eif\\:t\\:d}.%{eif\\:mod(t*10\\,10)\\:d}s':fontcolor=yellow:"
              "fontsize=44:x=(w-text_w)/2:y=h*0.52")
        if rotate:
            vf += ",transpose=2"
        voice = f"sine=frequency=220:duration={secs - quiet}:sample_rate=48000,volume=0.3"
        a = (f"anullsrc=r=48000:cl=mono,atrim=0:{quiet}[q];{voice}[s];[q][s]concat=n=2:v=0:a=1[a]"
             if quiet else f"{voice}[a]")
        target = out / f"{name}.mov"
        tmp = out / f"{name}.tmp.mov"
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"{src},format=yuv420p",
               "-filter_complex", f"[0:v]{vf}[v];{a}", "-map", "[v]", "-map", "[a]", "-t", str(secs),
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-c:a", "aac", "-b:a", "96k", str(tmp)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(r.stderr)
        if rotate:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-display_rotation", "-90",
                                "-i", str(tmp), "-c", "copy", str(target)], capture_output=True, text=True)
            if r.returncode != 0:
                sys.exit(r.stderr)
            tmp.unlink()
        else:
            tmp.replace(target)
        print(f"raw/{target.name}  {secs}s  {label}")


if __name__ == "__main__":
    main()
