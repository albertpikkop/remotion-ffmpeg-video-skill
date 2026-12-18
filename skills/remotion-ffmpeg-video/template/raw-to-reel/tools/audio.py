"""Sound helpers shared by the Raw to Reel tools. Pure Python and ffmpeg: no packages to install.

Loudness is measured in 10 ms frames as RMS in dB. The noise floor is the 10th percentile of a
file's frames, so "above the floor" means "louder than the room".
"""
import array
import json
import math
import subprocess
import sys
from pathlib import Path

SR = 16000
HOP = 160  # 10 ms at 16 kHz


def load_pcm(path, start=None, duration=None):
    """Mono 16 kHz float samples of a file's sound (optionally from `start` for `duration` s)."""
    cmd = ["ffmpeg", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path)]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    except FileNotFoundError:
        sys.exit("ffmpeg is not installed or not on PATH (SETUP.md, step 2).")
    except subprocess.CalledProcessError as err:
        sys.exit(f"ffmpeg could not read the sound of {path}: {err.stderr.decode(errors='replace').strip()}")
    samples = array.array("f")
    samples.frombytes(raw[: len(raw) // 4 * 4])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def frame_db(samples):
    """dB per 10 ms frame."""
    out = []
    for i in range(0, len(samples) - HOP + 1, HOP):
        chunk = samples[i:i + HOP]
        rms = math.sqrt(sum(x * x for x in chunk) / HOP) + 1e-9
        out.append(20 * math.log10(rms))
    return out


def noise_floor(db):
    if not db:
        return -120.0
    ordered = sorted(db)
    return ordered[len(ordered) // 10]


def window_max(db, t0, t1):
    """Loudest 10 ms frame between t0 and t1 seconds (at least one frame)."""
    a = max(0, int(t0 * 100))
    b = max(a + 1, int(t1 * 100))
    part = db[a:b]
    return max(part) if part else -120.0


def load_words(path):
    """Word times in seconds from words.json ([{text, start, end}]), or the same with
    w/s/e keys, startMs/endMs, or {"words": [...]}."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        sys.exit(f"{path}: cannot read word times ({err})")
    if isinstance(data, dict):
        data = data.get("words", [])
    words = []
    for w in data:
        text = w.get("text", w.get("w", ""))
        if "startMs" in w:
            start, end = w["startMs"] / 1000, w["endMs"] / 1000
        else:
            start, end = w.get("start", w.get("s")), w.get("end", w.get("e"))
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            sys.exit(f"{path}: a word without start and end times: {w!r}")
        words.append({"text": str(text).strip(), "start": float(start), "end": float(end)})
    return sorted(words, key=lambda w: w["start"])


def duration_of(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, check=True).stdout
        return float(out.strip())
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError) as err:
        sys.exit(f"ffprobe could not read the length of {path}: {err}")
