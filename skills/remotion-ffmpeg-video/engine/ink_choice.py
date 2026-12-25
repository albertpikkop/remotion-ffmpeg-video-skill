"""Dark or light letters, decided by what the camera filmed behind them.

A light, even wall takes dark letters, as if they were painted on it. Anything else takes white letters with a black
outline, which can be read on every picture. The footage itself is only looked at, never changed.
"""
from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

import headline_panel
import screen_place

LIGHT_WALL = 165.0  # everything behind the letters has to be at least this bright (0 to 255) for dark ink
DARK_PART = 4  # the darkest few per cent count: a sleeve or a shadow under the words is enough for white letters
MOMENTS = (0.08, 0.5, 0.92)
READERS = 6


def _moments(t0: float, t1: float, fps: int) -> list[int]:
    first = screen_place.frame_at(t0, fps)
    last = max(first, screen_place.frame_at(t1, fps) - 1)
    return sorted({round(first + (last - first) * share) for share in MOMENTS})


def _read(video: Path, frame: int, fps: int, size: tuple[int, int]) -> np.ndarray:
    """How bright every pixel of one frame is."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, (frame - 0.4) / fps):.4f}", "-i", str(video), "-frames:v", "1", "-vf",
         "scale=in_color_matrix=bt709:in_range=tv:out_range=pc,format=rgb24", "-f", "rawvideo", "-"],
        capture_output=True, stdin=subprocess.DEVNULL, check=True).stdout
    if len(raw) != size[0] * size[1] * 3:
        raise RuntimeError(f"No frame {frame} in {video.name}")
    picture = np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3).astype(np.float32)
    return picture @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def darkest_behind(bright: np.ndarray, place: screen_place.Place, box: dict[str, Any]) -> float:
    """The darkest few per cent of the footage behind one box of the screen."""
    height, width = bright.shape
    x0, x1 = (int((box[k] - place.left) / place.scale) for k in ("x0", "x1"))
    y0, y1 = (int((box[k] - place.top) / place.scale) for k in ("y0", "y1"))
    part = bright[max(0, y0):min(height, y1 + 1), max(0, x0):min(width, x1 + 1)]
    return float(np.percentile(part, DARK_PART)) if part.size else 0.0


def ink_for(darkest: list[float]) -> str:
    return "dark" if darkest and min(darkest) >= LIGHT_WALL else "light"


def fill_in(plan: dict[str, Any], spine: Path, clips: Path) -> dict[str, Any]:
    """The plan with the ink of every page, and of the logo in every shot, written into it (a new plan)."""
    if not headline_panel.is_enabled(plan):
        return plan
    fps, size = int(plan.get("fps", 30)), (int(plan.get("width", 1080)), int(plan.get("height", 1920)))
    shots, pages = plan["shots"], plan["headline_panel"]["pages"]
    behind, fixed = headline_panel.text_boxes(plan), headline_panel.fixed_boxes(plan)
    page_moments = {i: _moments(float(p["t0"]), float(p["t1"]), fps) for i, p in enumerate(pages) if p.get("ink", "auto") == "auto"}
    shot_moments = {i: _moments(float(s["t0"]), float(s["t1"]), fps) for i, s in enumerate(shots) if fixed and not s.get("logoInk")}

    def picture(frame: int) -> np.ndarray:
        shot = screen_place.shot_at(shots, frame, fps)
        if shot["kind"] == "broll_full":
            return _read(clips / f"{shot['clip']}.mp4", frame - screen_place.frame_at(shot["t0"], fps), fps, size)
        return _read(spine, frame, fps, size)

    def choose(frames: list[int], boxes: list[dict[str, Any]]) -> str:
        return ink_for([darkest_behind(seen[f], screen_place.place_of(screen_place.shot_at(shots, f, fps), f, fps, size), b)
                        for f in frames for b in boxes])

    wanted = sorted({f for found in (*page_moments.values(), *shot_moments.values()) for f in found})
    with ThreadPoolExecutor(max_workers=READERS) as pool:
        seen = dict(zip(wanted, pool.map(picture, wanted)))
    inked = [{**p, "ink": choose(page_moments[i], [b for b in behind if b["page"] == i])} if i in page_moments else p
             for i, p in enumerate(pages)]
    logos = [{**s, "logoInk": choose(shot_moments[i], fixed)} if i in shot_moments else s for i, s in enumerate(shots)]
    return {**plan, "shots": logos, "headline_panel": {**plan["headline_panel"], "pages": inked}}
