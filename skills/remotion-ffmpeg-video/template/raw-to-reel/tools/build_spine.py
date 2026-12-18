"""Build the spine: the best takes of your talking head, cut piece by piece and joined.

    python3 tools/build_spine.py plan.json public/spine.mp4

plan.json (paths relative to the plan file):
    {"fps": 30, "size": "1080x1920",
     "pieces": [{"source": "raw/take-1.mp4", "in": 1.20, "out": 3.85}, ...]}

Each piece is cut on its own (the seek before the input, so it is frame exact) and its frame
count checked; the sound of each piece is cut to the same length as WAV, with a 8 ms fade at each
end against clicks, so sound and picture stay in sync over any number of pieces. Then the pieces
are joined with the concat demuxer. Never one filter graph trimming many pieces of one source.

Also writes <output>.cuts.json: the time of every join on the spine's timeline, for cutcheck.py.
Before building, run outpoints.py on the same plan: every piece must end after its last word.
Refuses to write over an existing file.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

FADE_S = 0.008


def run(cmd):
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except FileNotFoundError:
        sys.exit("ffmpeg is not installed or not on PATH (SETUP.md, step 2).")
    except subprocess.CalledProcessError as err:
        sys.exit(f"ffmpeg failed: {' '.join(cmd[:8])} ...\n{err.stderr.decode(errors='replace').strip()}")


def count_frames(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                          "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip())


def load_plan(path):
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        sys.exit(f"{path}: cannot read the plan ({err})")
    pieces = plan.get("pieces")
    if not isinstance(pieces, list) or not pieces:
        sys.exit(f"{path}: no pieces")
    for i, p in enumerate(pieces, 1):
        src = path.parent / str(p.get("source", ""))
        if not src.is_file():
            sys.exit(f"piece {i}: source {src} not found")
        if not isinstance(p.get("in"), (int, float)) or not isinstance(p.get("out"), (int, float)) or p["out"] <= p["in"]:
            sys.exit(f"piece {i}: needs in < out, in seconds")
    w, h = str(plan.get("size", "1080x1920")).split("x")
    return int(plan.get("fps", 30)), int(w), int(h), pieces


def cut_piece(src, a, frames, fps, w, h, vout, aout):
    dur = frames / fps
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,format=yuv420p"
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.6f}", "-i", str(src), "-an", "-vf", vf, "-r", str(fps),
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "fast", "-crf", "12", str(vout)])
    af = f"afade=t=in:d={FADE_S},afade=t=out:st={max(0.0, dur - FADE_S):.6f}:d={FADE_S},apad"
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.6f}", "-i", str(src), "-vn", "-af", af, "-t", f"{dur:.6f}",
         "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(aout)])


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    plan_path, out = Path(argv[0]), Path(argv[1])
    if out.exists():
        sys.exit(f"{out} already exists. Give a new name; nothing is written over.")
    fps, w, h, pieces = load_plan(plan_path)
    cuts, total_frames = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        vlist, alist = [], []
        for i, p in enumerate(pieces):
            a = round(p["in"] * fps) / fps
            frames = round(p["out"] * fps) - round(p["in"] * fps)
            v, s = tmp / f"p{i:03}.mp4", tmp / f"p{i:03}.wav"
            cut_piece(plan_path.parent / p["source"], a, frames, fps, w, h, v, s)
            got = count_frames(v)
            if got != frames:
                sys.exit(f"piece {i + 1}: {got} frames, expected {frames}. The source may be variable frame rate: prepare it first (reel template, npm run prep).")
            total_frames += frames
            cuts.append(round(total_frames / fps, 4))
            vlist.append(f"file '{v.name}'")
            alist.append(f"file '{s.name}'")
            print(f"piece {i + 1}: {p['source']} {p['in']:.3f} to {p['out']:.3f} s, {frames} frames")
        (tmp / "v.txt").write_text("\n".join(vlist) + "\n")
        (tmp / "a.txt").write_text("\n".join(alist) + "\n")
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "v.txt"), "-c", "copy", str(tmp / "v.mp4")])
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "a.txt"), "-c", "copy", str(tmp / "a.wav")])
        out.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-v", "error", "-n", "-i", str(tmp / "v.mp4"), "-i", str(tmp / "a.wav"), "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
    cuts_file = out.with_name(out.name + ".cuts.json")
    cuts_file.write_text(json.dumps({"fps": fps, "cuts": cuts[:-1], "end": cuts[-1]}, indent=1) + "\n")
    print(f"spine: {out}, {total_frames / fps:.2f} s, {len(pieces)} pieces. Joins: {cuts_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
