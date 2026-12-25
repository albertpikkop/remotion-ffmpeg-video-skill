"""Does a scene begin calmly? A first picture that is far too light, or a phone that sets its brightness anew right after the cut, is seen as a flash."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

LOOK_S = 0.6  # so much of the beginning is looked at
FLASH = 8.0  # of 255: the first picture is this much lighter or darker than the ones after it
JUMP = 5.0  # of 255: from one picture to the next, and it stays so
SMALL = (54, 96)


class SceneFlashes(RuntimeError):
    """The scene would begin with one picture of another brightness."""


def brightness(clip: Path, fps: int, start_s: float = 0.0, speed: float = 1.0, focus: tuple[float, float] = (0.5, 0.5)) -> list[float]:
    """The first pictures of a scene. A prepared clip needs only clip and fps; a raw one also where and how the plan takes it."""
    wide, tall = SMALL
    raw = subprocess.run(["ffmpeg", "-v", "error", *(["-ss", f"{start_s:.4f}"] if start_s > 0 else []), "-i", str(clip), "-frames:v", str(round(LOOK_S * fps)), "-vf",
                          f"setpts=PTS/{speed:.4f},fps={fps},scale={wide}:{tall}:force_original_aspect_ratio=increase:flags=area,"
                          f"crop={wide}:{tall}:(iw-{wide})*{focus[0]:.4f}:(ih-{tall})*{focus[1]:.4f}",
                          "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return [float(v) for v in np.frombuffer(raw, np.uint8).reshape(-1, SMALL[0] * SMALL[1]).mean(1)]


def odd_first(light: list[float]) -> bool:
    """One picture of another brightness, and calm after it."""
    return len(light) >= 4 and abs(light[0] - light[1]) > FLASH and max(light[1:4]) - min(light[1:4]) < FLASH / 2


def jump_at(light: list[float]) -> int | None:
    """The first picture of a new brightness that stays."""
    for i in range(2, len(light) - 2):
        before, after = sorted(light[max(0, i - 3):i]), sorted(light[i:i + 3])
        if abs(light[i] - light[i - 1]) > JUMP and abs(before[len(before) // 2] - after[1]) > JUMP:
            return i
    return None


def look(clip: Path, name: str, start_s: float, speed: float, fps: int) -> str | None:
    """A warning, or None. Stops where the scene would begin with a flash."""
    return judge(brightness(clip, fps), name, start_s, speed, fps)


def judge(light: list[float], name: str, start_s: float, speed: float, fps: int) -> str | None:
    if odd_first(light):
        raise SceneFlashes(f"scene {name!r}: its first picture is much {'lighter' if light[0] > light[1] else 'darker'} than the next ones "
                           f"({light[0]:.0f} against {light[1]:.0f} of 255), which is seen as a flash. Start it later: start_s {start_s + 2 * speed / fps:.2f} (in a short plan: clip_from).")
    jump = jump_at(light)
    if jump is None:
        return None
    return (f"scene {name!r}: the camera changes its brightness {jump / fps:.2f} s after the cut ({light[jump - 1]:.0f} to {light[jump]:.0f} of 255). "
            f"Better start it later: start_s {start_s + (jump + 1) * speed / fps:.2f} (in a short plan: clip_from).")
