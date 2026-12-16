#!/usr/bin/env python3
"""Make phone clips ready for the reel: 1080 by 1920, 30 fps, H.264, AAC, SDR.

    python3 scripts/prep_clips.py raw public/clips          (Mac, Linux)
    py -3 scripts\\prep_clips.py raw public\\clips          (Windows)

Reads every video in the first folder and writes one .mp4 per clip, same name, into the
second. Never changes or deletes the originals. Also writes clips.json there: each clip's
length, where the speaking starts, and what was changed, so the check and the AI can read it.

What it fixes: sideways phone video (rotation), 4K and 60 fps (too slow to render),
iPhone HDR (washed-out colours), variable frame rate, missing sound, and location data in
the file (removed). Landscape video is cropped to the middle; say so to the owner.
"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

W, H, FPS = 1080, 1920, 30
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".mkv", ".webm", ".avi"}
HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}


def need(tool):
    if not shutil.which(tool):
        sys.exit(f"{tool} is not installed. Mac: brew install ffmpeg. Windows: winget install Gyan.FFmpeg, then reopen the terminal.")


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        return None
    return json.loads(out.stdout)


def rotation(stream):
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(float(sd["rotation"]))
    tag = (stream.get("tags") or {}).get("rotate")
    return int(tag) if tag else 0


def speech_start(path, seconds):
    """Seconds of quiet at the very start of the clip (0 when it starts with sound)."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-t", str(min(seconds, 8)), "-i", str(path),
         "-af", "silencedetect=noise=-35dB:d=0.2", "-vn", "-f", "null", "-"],
        capture_output=True, text=True,
    ).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    if starts and starts[0] <= 0.05 and ends:
        return round(ends[0], 2)
    return 0.0


def has_zscale():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return " zscale " in out


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    need("ffmpeg"); need("ffprobe")
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    if not src.is_dir():
        sys.exit(f"No folder {src}. Put the phone clips there first.")
    clips = sorted(p for p in src.iterdir() if p.suffix.lower() in VIDEO_EXT)
    if not clips:
        sys.exit(f"No video files in {src}.")
    # Two inputs that make the same output ("3a.mov" and "3a.mp4", or "3A.MOV" on a Mac or
    # Windows disk) would write one over the other: stop before anything is made.
    by_out = {}
    for p in clips:
        by_out.setdefault(p.stem.lower(), []).append(p.name)
    same = [names for names in by_out.values() if len(names) > 1]
    if same:
        sys.exit("Stopped, nothing prepared: " + "; ".join(" and ".join(n) + f" would both become {Path(n[0]).stem}.mp4" for n in same)
                 + ". Rename one of each pair (for example 3a and 3b), then run this again.")
    dst.mkdir(parents=True, exist_ok=True)
    zscale = None
    manifest = {}
    for p in clips:
        info = probe(p)
        v = next((s for s in (info or {}).get("streams", []) if s.get("codec_type") == "video"), None)
        if not v:
            print(f"SKIP {p.name}: not a video ffmpeg can read")
            continue
        a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
        rot = rotation(v)
        w, h = int(v["width"]), int(v["height"])
        if rot in (90, -90, 270, -270):
            w, h = h, w
        dur = float(info["format"].get("duration") or v.get("duration") or 0)
        hdr = v.get("color_transfer") in HDR_TRANSFERS
        notes = []
        vf = []
        if hdr:
            if zscale is None:
                zscale = has_zscale()
            if zscale:
                vf += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                       "tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv"]
                notes.append("HDR turned into normal colour")
            else:
                notes.append("HDR, and this ffmpeg cannot convert it: colours may look pale. Film with Most Compatible / SDR")
        if w > h:
            notes.append("landscape: cropped to the middle. Film upright next time")
        vf += [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", f"fps={FPS}",
               "setsar=1", "format=yuv420p"]
        out = dst / (p.stem + ".mp4")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(p)]
        if not a:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            notes.append("no sound: silence added")
        cmd += ["-map", "0:v:0", "-map", "0:a:0" if a else "1:a:0", "-vf", ",".join(vf),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", str(FPS), "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
                "-map_metadata", "-1", "-movflags", "+faststart", "-shortest", str(out)]
        t0 = time.time()
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"FAIL {p.name}: {r.stderr.strip()[-400:]}")
            continue
        made = probe(out)
        seconds = round(float(made["format"]["duration"]), 2)
        start = speech_start(out, seconds)
        manifest[out.name] = {
            "source": p.name, "seconds": seconds, "speech_starts_at": start,
            "source_size": f"{w}x{h}", "source_fps": v.get("avg_frame_rate"), "notes": notes,
        }
        print(f"OK   {p.name} -> {out.name}  {seconds}s, speech at {start}s, {time.time() - t0:.1f}s to prepare"
              + (f"  ({'; '.join(notes)})" if notes else ""))
    (dst / "clips.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Wrote {dst / 'clips.json'} for {len(manifest)} clip(s).")
    if len(manifest) < len(clips):
        sys.exit(1)


if __name__ == "__main__":
    main()
