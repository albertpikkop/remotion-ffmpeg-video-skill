"""Faces in the footage, found with Apple Vision on this Mac (faces.swift), so that no word is written over one.

A scene the plan says nothing about is looked at here. Where the plan does say where his face is, a look makes sure
that it is true: a box in the wrong place would let every page pass.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, NamedTuple

import headline_panel
import screen_place
from color_convert import apple_tools_available, build_swift_tool

SWIFT_SRC = Path(__file__).resolve().parent / "faces.swift"
LOOK = 540  # width of the pictures that are looked at
SMALL = 0.1  # of the width: smaller faces are people far behind him, or a picture on a wall
READERS = 6

Still = Callable[[int, int, Path], None]  # (shot, frame of the video, where to write): the footage alone, LOOK pixels wide


class Seen(NamedTuple):
    plan: dict[str, Any]  # with "facesSeen" in every shot that was looked up
    errors: list[str]


def available() -> bool:
    return apple_tools_available(SWIFT_SRC)


def find(pictures: list[Path]) -> list[list[list[float]]]:
    """For every picture the boxes of the faces in it, in its own pixels."""
    if not pictures:
        return []
    done = subprocess.run([str(build_swift_tool(SWIFT_SRC, library=False)), *map(str, pictures)], capture_output=True, text=True, timeout=300)
    lines = done.stdout.splitlines()
    if done.returncode != 0 or len(lines) != len(pictures):
        raise RuntimeError(f"Looking for faces failed: {done.stderr.strip()[-500:]}")
    return [json.loads(line) for line in lines]


def _wanted(plan: dict[str, Any]) -> list[tuple[int, int]]:
    """Which shot at which frame: three looks where nobody says anything, one where the plan has an answer."""
    found: set[tuple[int, int]] = set()
    for stretch in headline_panel.stretches(plan):
        known, moments = headline_panel.faces_in(plan, stretch.shot), stretch.moments()
        found |= {(stretch.shot, frame) for frame in (moments[len(moments) // 2:][:1] if known else moments)}
    return sorted(found)


def _inside(face: list[float], box: list[float]) -> bool:
    x, y = (face[0] + face[2]) / 2, (face[1] + face[3]) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def look(plan: dict[str, Any], still: Still, check_boxes: bool = True) -> Seen:
    """Look at the footage under all words. check_boxes: also at the shots for which the plan gives a box."""
    width = int(plan.get("width", 1080))
    wanted = [(shot, frame) for shot, frame in _wanted(plan) if check_boxes or not headline_panel.faces_in(plan, shot)]
    with tempfile.TemporaryDirectory(prefix="faces-") as folder:
        pictures = [Path(folder) / f"{shot}-{frame}.png" for shot, frame in wanted]
        with ThreadPoolExecutor(max_workers=READERS) as pool:
            list(pool.map(lambda job: still(*job), [(shot, frame, path) for (shot, frame), path in zip(wanted, pictures)]))
        found = find(pictures)
    seen: dict[int, list[list[float]]] = {shot: [] for shot, _ in wanted}  # shot: [frame, left, top, right, bottom] of every face
    for (shot, frame), faces in zip(wanted, found):
        large = [[round(v * width / LOOK, 1) for v in face] for face in faces if face[2] - face[0] >= SMALL * LOOK]
        seen = {**seen, shot: [*seen[shot], *([frame, *face] for face in large)]}
    said = {n: headline_panel.faces_in(plan, n) for n in seen}
    errors = [f"shots[{n}]: the plan says his face is at {[round(v) for v in said[n][0]]}, but it is seen at {[round(v) for v in seen[n][0][1:]]} "
              "(pixels of the footage). Correct faceBox or headline_panel.face_box."
              for n in sorted(seen) if said[n] and seen[n] and not any(_inside(face, box) for _, *face in seen[n] for box in said[n])]
    shots = [{**shot, "facesSeen": seen[n]} if n in seen and not said[n] else shot for n, shot in enumerate(plan["shots"])]
    return Seen({**plan, "shots": shots}, errors)


def prepared(plan: dict[str, Any], spine: Path, clips: Path) -> Still:
    """Pictures from the footage the render has prepared."""
    fps = int(plan.get("fps", 30))

    def still(index: int, frame: int, out: Path) -> None:
        shot = plan["shots"][index]
        scene = shot["kind"] == "broll_full"
        source, at = (clips / f"{shot['clip']}.mp4", frame - screen_place.frame_at(shot["t0"], fps)) if scene else (spine, frame)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, (at - 0.4) / fps):.4f}", "-i", str(source), "-frames:v", "1", "-vf", f"scale={LOOK}:-2", str(out)],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)

    return still
