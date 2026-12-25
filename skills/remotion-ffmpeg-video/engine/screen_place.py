"""Where the footage sits on the screen in every frame: its size and its top left corner.

The template draws the picture with the same numbers, so a point in the footage (his hand) and the words on the screen
can be put together exactly.
"""
from __future__ import annotations

import math
from typing import Any, NamedTuple

FOOTAGE_KINDS = ("talking", "end_hold", "broll_full")
USUAL_ORIGIN = "50% 40%"


class Place(NamedTuple):
    scale: float
    left: float
    top: float


def frame_at(seconds: float, fps: int) -> int:
    """The frame of a moment, rounded as the template rounds it: a half goes up."""
    return math.floor(float(seconds) * fps + 0.5)


def shot_at(shots: list[dict[str, Any]], frame: int, fps: int) -> dict[str, Any]:
    return next((s for s in reversed(shots) if frame >= frame_at(s["t0"], fps)), shots[0])


def join_shots(shots: list[dict[str, Any]], total_s: float) -> list[dict[str, Any]]:
    """Every shot lasts until the next one starts, the last one to the very end: a gap of a frame is a black picture."""
    ends = [*(float(s["t0"]) for s in shots[1:]), float(total_s)]
    return [{**shot, "t1": max(float(shot["t1"]), end)} for shot, end in zip(shots, ends)]


def zoom_range(shot: dict[str, Any]) -> tuple[float, float]:
    first_key, last_key = ("zoomFrom", "zoomTo") if shot["kind"] == "broll_full" else ("scaleFrom", "scaleTo")
    first = float(shot.get(first_key, 1.0))
    return first, float(shot.get(last_key, first))


def _origin(shot: dict[str, Any]) -> tuple[float, float]:
    x, y = str(shot.get("origin", USUAL_ORIGIN)).split()
    return float(x.rstrip("%")) / 100, float(y.rstrip("%")) / 100


def place_of(shot: dict[str, Any], frame: int, fps: int, size: tuple[int, int]) -> Place:
    width, height = size
    start = frame_at(shot["t0"], fps)
    share = min(1.0, max(0.0, (frame - start) / max(1, frame_at(shot["t1"], fps) - start)))
    first, last = zoom_range(shot)
    zoom = first + (last - first) * share
    ox, oy = _origin(shot)
    return Place(zoom, ox * width * (1 - zoom), float(shot.get("brollShiftY", 0)) + oy * height * (1 - zoom))


def on_screen(shots: list[dict[str, Any]], frame: int, x: float, y: float, fps: int, size: tuple[int, int]) -> tuple[float, float]:
    """A point of the footage, where the viewer sees it."""
    place = place_of(shot_at(shots, frame, fps), frame, fps, size)
    return round(place.left + x * place.scale, 1), round(place.top + y * place.scale, 1)


def errors(shots: list[dict[str, Any]], size: tuple[int, int]) -> list[str]:
    """The picture has to fill the screen from edge to edge: nothing is drawn beside it, above it or under it."""
    found: list[str] = []
    for i, shot in enumerate(shots):
        if not isinstance(shot, dict) or shot.get("kind") not in FOOTAGE_KINDS:
            continue
        try:
            start, end = frame_at(shot["t0"], 30), frame_at(shot["t1"], 30)
            places = [place_of(shot, frame, 30, size) for frame in (start, end)]
        except (KeyError, TypeError, ValueError):
            found.append(f"shots[{i}].origin must read like '50% 40%', and its sizes and shift must be numbers.")
            continue
        for place in places:
            right, bottom = place.left + size[0] * place.scale, place.top + size[1] * place.scale
            if place.left > 0.5 or place.top > 0.5 or right < size[0] - 0.5 or bottom < size[1] - 0.5:
                found.append(f"shots[{i}]: the picture does not fill the screen (x {place.left:.0f} to {right:.0f}, "
                             f"y {place.top:.0f} to {bottom:.0f}). Show it as it was filmed, or a little larger.")
                break
    return found
