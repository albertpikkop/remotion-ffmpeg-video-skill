"""Contact sheets: one frame every STEP seconds, 4 x 4 per sheet, to look at every one yourself.

    python3 tools/sheets.py out/reel-<date>.mp4 out/sheets-<date> [--step 0.5] [--from 0] [--to END]

Each sheet is named by its time span (sheet-012.0-019.5s.jpg) and frames run left to right, top
to bottom, STEP seconds apart. Needs only ffmpeg. Refuses a folder that already has sheets in it.
Use a smaller step (0.25) for the effect moments, and look at them at full size too.
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio  # noqa: E402

COLS, ROWS = 4, 4
THUMB = "270:480"


def sheet_spans(t0, t1, step):
    per = COLS * ROWS
    times, t = [], t0
    while t <= t1 + 1e-6:
        times.append(round(t, 3))
        t += step
    return [times[i:i + per] for i in range(0, len(times), per)]


def make_sheet(video, times, step, out):
    vf = f"fps=1/{step},scale={THUMB},tile={COLS}x{ROWS}:padding=4:color=black"
    span = times[-1] - times[0] + step
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-n", "-ss", f"{times[0]:.3f}", "-t", f"{span:.3f}", "-i", str(video),
                        "-vf", vf, "-frames:v", "1", "-q:v", "3", str(out)], check=True, capture_output=True)
    except FileNotFoundError:
        sys.exit("ffmpeg is not installed or not on PATH (SETUP.md, step 2).")
    except subprocess.CalledProcessError as err:
        sys.exit(f"ffmpeg failed on {out.name}: {err.stderr.decode(errors='replace').strip()}")


def main(argv):
    ap = argparse.ArgumentParser(description="Contact sheets of a video.")
    ap.add_argument("video")
    ap.add_argument("out_dir")
    ap.add_argument("--step", type=float, default=0.5)
    ap.add_argument("--from", dest="t0", type=float, default=0.0)
    ap.add_argument("--to", dest="t1", type=float)
    a = ap.parse_args(argv)
    if a.step <= 0:
        sys.exit("--step must be above 0")
    out = Path(a.out_dir)
    if out.exists() and any(out.glob("sheet-*.jpg")):
        sys.exit(f"{out} already has sheets. Give a new folder; nothing is written over.")
    out.mkdir(parents=True, exist_ok=True)
    t1 = a.t1 if a.t1 is not None else audio.duration_of(a.video) - 0.05
    for times in sheet_spans(a.t0, t1, a.step):
        name = out / f"sheet-{times[0]:05.1f}-{times[-1]:05.1f}s.jpg"
        make_sheet(a.video, times, a.step, name)
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
