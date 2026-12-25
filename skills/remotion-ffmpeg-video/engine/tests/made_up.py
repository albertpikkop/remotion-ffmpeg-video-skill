"""Invented footage for the tests: small videos, a voice that is no voice, and captions drawn by hand.

The captions are set here once more from the numbers in Reel.tsx, on purpose not with the engine's own code: a check
that was tried only with its own drawing would find anything.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parent.parent / "template" / "public" / "fonts"
RATE = 48000
WALL = (196, 204, 190)  # a light wall in daylight
CREAM = (250, 241, 228)
HD = ("-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-color_primaries", "bt709",
      "-color_trc", "bt709", "-colorspace", "bt709", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709")
SHADOW = ((0, 3, 5, 0.92), (0, 0, 11, 0.72), (2, 2, 0, 0.85), (-1, -1, 0, 0.72))  # right, down, softness, how dark


def wall(width: int, height: int, colour: tuple[int, int, int] = WALL) -> np.ndarray:
    return np.full((height, width, 3), colour, np.uint8)


def write_video(path: Path, pictures: list[np.ndarray], fps: int = 30) -> Path:
    height, width = pictures[0].shape[:2]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", *HD, str(path)],
                   input=b"".join(p.tobytes() for p in pictures), check=True)
    return path


def with_caption(picture: np.ndarray, text: str, top: int, right: int = 40, colour: tuple[int, int, int] = CREAM,
                 strength: float = 1.0) -> np.ndarray:
    """One caption as the template sets it: Inter Black, in the middle between 40 and the right margin, a soft shadow."""
    plain = text.replace("==", "")
    size = 46 if len(plain) > 29 else 52 if len(plain) > 25 else 58 if len(plain) > 21 else 66
    font = ImageFont.truetype(str(FONTS / "Inter-Black.ttf"), size)
    width = picture.shape[1]
    wide = font.getlength(plain) - 0.6 * len(plain)
    x, baseline = 40 + (width - 40 - right - wide) / 2, top + 4 + 0.943775 * size
    mask = Image.new("L", (width, picture.shape[0]), 0)
    for n, letter in enumerate(plain):
        at = x + font.getlength(plain[:n + 1]) - font.getlength(letter) - 0.6 * n
        ImageDraw.Draw(mask).text((at, baseline), letter, font=font, fill=255, anchor="ls")
    under = picture.astype(np.float32)
    for right_by, down_by, blur, dark in SHADOW:
        shadow = ImageChops.offset(mask, right_by, down_by).filter(ImageFilter.GaussianBlur(blur))
        under = under * (1 - np.asarray(shadow, np.float32)[..., None] / 255 * dark * strength)
    letters = np.asarray(mask, np.float32)[..., None] / 255 * strength
    return np.clip(under * (1 - letters) + np.array(colour, np.float32) * letters, 0, 255).astype(np.uint8)


def voice(words: list[tuple[float, float]], seconds: float) -> np.ndarray:
    """Something with the loudness of a voice between the given times, and a quiet room everywhere else."""
    t = np.arange(int(round(seconds * RATE))) / RATE
    room = np.random.default_rng(5).normal(0, 0.0006, len(t))
    # the overtones start one after another, so that no sharp peaks add up: a voice has none like that either
    pitch = 2 * np.pi * 140 * t + 1.5 * np.sin(2 * np.pi * 3.1 * t)  # it goes up and down a little, so no two moments are the same
    tone = sum(np.sin(k * pitch - np.pi * k * k / 24) / k for k in range(1, 24)) * (0.75 + 0.25 * np.sin(2 * np.pi * 4.5 * t))
    loud = np.zeros(len(t))
    for start, end in words:
        edge = np.minimum(np.clip((t - start) / 0.012, 0, 1), np.clip((end - t) / 0.012, 0, 1))
        loud = np.maximum(loud, edge)
    return (room + 0.12 * tone * loud).astype(np.float32)


def _source(picture: str, seconds: float, size: tuple[int, int], fps: int) -> list[str]:
    """picture: any test picture of ffmpeg. "testsrc2" moves, "color=c=black" does not."""
    return ["-f", "lavfi", "-i", f"{picture}{':' if '=' in picture else '='}s={size[0]}x{size[1]}:r={fps}:d={seconds:.3f}"]


def write_recording(path: Path, words: list[tuple[float, float]], seconds: float, size: tuple[int, int] = (270, 480), fps: int = 30,
                    picture: str = "testsrc2") -> Path:
    """A recording with that voice."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-", *_source(picture, seconds, size, fps), "-map", "1:v",
                    "-map", "0:a", *HD, "-c:a", "aac", "-b:a", "192k", "-t", f"{seconds:.3f}", str(path)], input=voice(words, seconds).tobytes(), check=True)
    return path


def write_clip(path: Path, picture: str, seconds: float, size: tuple[int, int] = (270, 480), fps: int = 30) -> Path:
    """A clip without sound."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", *_source(picture, seconds, size, fps), *HD, str(path)], check=True)
    return path
