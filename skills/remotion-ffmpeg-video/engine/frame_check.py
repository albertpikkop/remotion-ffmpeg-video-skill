"""One wrong picture in the finished video: a frame much darker than the one before it and the one after it.

At normal speed it is a flicker, on a phone it looks like a broken cut. The usual black test only counts black that
lasts longer. Every frame is compared, also the first and the last one.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import numpy as np

import first_pictures

SMALL = (108, 192)
MUCH_DARKER = 0.55  # less than this share of the light of both neighbours
LEAST_STEP = 2.0  # of 255: under this nobody sees a difference, not even in a night scene
LONGEST_S = 0.1  # what stays dark longer is a scene, or black, which has its own check


def brightness(video: Path) -> np.ndarray:
    """The mean brightness of every single frame, 0 to 255."""
    width, height = SMALL
    done = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0", "-vf", f"scale={width}:{height}:flags=area,format=gray",
                           "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[-300:])
    return np.frombuffer(done.stdout, np.uint8).reshape(-1, width * height).mean(axis=1)


def dark_runs(light: np.ndarray, longest: int) -> list[tuple[int, int]]:
    """(first frame, how many) for every short stretch that is much darker than the picture on both sides of it."""
    found: list[tuple[int, int]] = []
    count, at = len(light), 0
    while at < count:
        run = next((n for n in range(1, longest + 1) if _much_darker(light, at, n)), 0)
        found = [*found, (at, run)] if run else found
        at += max(1, run)
    return found


def _much_darker(light: np.ndarray, at: int, length: int) -> bool:
    beside = [float(light[i]) for i in (at - 1, at + length) if 0 <= i < len(light)]
    if at + length > len(light) or not beside:
        return False
    darkest_beside, brightest = min(beside), float(light[at:at + length].max())
    step = darkest_beside - brightest
    return brightest < MUCH_DARKER * darkest_beside and step > LEAST_STEP and step > 2 * _fade_beside(light, at, length)


def _fade_beside(light: np.ndarray, at: int, length: int) -> float:
    """The first and the last frame have a neighbour on one side only. In a fade that side changes just as fast: no wrong frame."""
    if at > 0 and at + length < len(light):
        return 0.0
    near, far = (at - 1, at - 2) if at > 0 else (at + length, at + length + 1)
    return max(0.0, float(light[far]) - float(light[near])) if 0 <= far < len(light) else 0.0


def flashes(light: np.ndarray, cuts: list[int], fps: int) -> list[dict[str, Any]]:
    """Cuts whose first picture is much lighter or darker than the ones after it, by the rule for the beginning of a scene. cuts: frames."""
    seen = [(at, [float(v) for v in light[at:at + 4]]) for at in sorted(set(cuts))]
    return [{"frame": at, "time_s": round(at / fps, 3), "light": round(after[0], 1), "next": round(after[1], 1)} for at, after in seen if first_pictures.odd_first(after)]


def look(video: Path, fps: int, expected: int | None = None, cuts: list[int] | None = None) -> dict[str, Any]:
    """passed is only True when every frame was seen. expected: how many there have to be, where that is known.

    cuts: the frames at which a new picture begins. flashes: those that begin with one of another brightness; judged on its own."""
    try:
        light = brightness(video)
    except (OSError, RuntimeError, ValueError) as error:
        return {"passed": False, "frames": 0, "dark": [], "problem": f"{video.name} cannot be looked at: {error}"}
    if len(light) < 3:
        return {"passed": False, "frames": len(light), "dark": [], "problem": f"{video.name} has only {len(light)} frame(s): nothing to compare."}
    if expected is not None and len(light) < expected:
        return {"passed": False, "frames": len(light), "dark": [], "problem": f"only {len(light)} of {expected} frames could be seen."}
    dark = [{"frame": at, "time_s": round(at / fps, 3), "frames": length, "light": round(float(light[at]), 1)}
            for at, length in dark_runs(light, max(1, int(LONGEST_S * fps)))]
    return {"passed": not dark, "frames": len(light), "dark": dark, "flashes": flashes(light, cuts or [], fps), "problem": None}
