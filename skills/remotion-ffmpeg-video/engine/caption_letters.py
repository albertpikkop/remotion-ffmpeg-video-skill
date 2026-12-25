"""Are the words of a caption really on the finished picture?

Every word is worked out once more with the font files and the numbers of the template (section 8 of Reel.tsx): which
letters, where, how large, in which colour. The finished video has to show exactly these letters in that place. Bright
footage, a lamp or a white shirt in the same spot is not a caption, and a caption nobody can look at is a failure.
"""
from __future__ import annotations

import math
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, NamedTuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import screen_place

FONT_DIR = Path(__file__).resolve().parent / "template" / "public" / "fonts"
FONTS = {700: FONT_DIR / "Inter-Bold.ttf", 800: FONT_DIR / "Inter-ExtraBold.ttf", 900: FONT_DIR / "Inter-Black.ttf"}
LEFT = 40  # the template centres captions between this and the right margin
SPACING = -0.6  # letter spacing in pixels
PAD_X, PAD_Y = 8, 4
LINE = 1.16
RISE = LINE / 2 + (0.96875 - 0.2412) / 2  # from the top of a line to its baseline, in font sizes (Inter)
SIZES = ((29, 46), (25, 52), (21, 58), (0, 66))  # more letters than this: that size
WIPE_DONE = 0.95  # a raw/edited wipe shows a whole caption only from here on
COLOURS = {"captionColor": "#FFFFFF", "highlight": "#FFE56B"}  # the defaults of the template
HEX = re.compile(r"\A#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\Z")

AROUND = 14  # pixels kept around a word
SEARCH = 6  # a word may stand this far from where it was worked out
SAME = 128.0  # a pixel this far from the colour of the letters has nothing of it
THERE = 0.4  # letters that are there reach 0.7 and more, a picture without them stays under 0.1
GIVE_UP = 5  # a caption that failed on so many pictures needs no further look


class Word(NamedTuple):
    text: str
    x: float
    y: float
    size: int
    weight: int
    marked: bool


class Letters(NamedTuple):
    left: int
    top: int
    core: np.ndarray
    ring: np.ndarray


def hex_rgb(colour: Any, fallback: str = "#FFFFFF") -> np.ndarray:
    text = str(colour or "").strip()
    text = (text if HEX.match(text) else fallback).lstrip("#")
    text = "".join(c * 2 for c in text) if len(text) == 3 else text
    return np.array([int(text[i:i + 2], 16) for i in (0, 2, 4)], np.float32)


def split_marked(text: str, highlights: list[str] | None = None) -> list[tuple[str, bool]]:
    """The ==marked== parts, or the listed ones, cut out as the template cuts them."""
    if "==" in text:
        parts = [p for p in re.split(r"(==.+?==)", text) if p]
        return [(p[2:-2], True) if p.startswith("==") and p.endswith("==") and len(p) > 4 else (p, False) for p in parts]
    wanted, runs, rest = [h for h in highlights or [] if h], [], text
    while rest:
        found = [(rest.lower().find(h.lower()), -n, len(h)) for n, h in enumerate(wanted)]
        first = min(((at, -order, length) for at, order, length in found if at >= 0), default=None)
        if first is None:
            return [*runs, (rest, False)]
        at, _, length = first
        runs = [*runs, *([(rest[:at], False)] if at else []), (rest[at:at + length], True)]
        rest = rest[at + length:]
    return runs


@lru_cache(maxsize=64)
def font_of(weight: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS[weight]), max(1, size))


def _width(text: str, weight: int, size: int) -> float:
    return font_of(weight, size).getlength(text) + SPACING * len(text)


def _half_up(value: float) -> int:
    return math.floor(value + 0.5)


def right_margin(plan: dict[str, Any]) -> int:
    """What the template keeps free on the right: the safe area and a little more."""
    safe = (plan.get("qa") or {}).get("safe_area") or {}
    return int(safe.get("right_px", 130)) + 8 if isinstance(safe, dict) and safe.get("enabled", False) else 40


def _runs(caption: dict[str, Any], plan: dict[str, Any]) -> list[tuple[str, bool, int]]:
    raw = str(caption.get("text", ""))
    length = len(raw.replace("==", "").encode("utf-16-le")) // 2  # as the browser counts
    text = re.sub(r"\s+", " ", raw).strip()
    size = _half_up(next(px for more, px in SIZES if length > more or more == 0) * float(plan.get("caption_scale") or 1.0))
    larger = float(plan.get("caption_emphasis_scale") or 1.0)
    grown = larger > 1.001
    runs = split_marked(text, caption.get("highlights"))
    return [(t.strip() if marked and grown else t, marked, _half_up(size * larger) if marked and grown else size) for t, marked in runs]


def words_of(caption: dict[str, Any], plan: dict[str, Any], top: int) -> list[Word]:
    """Every word of one caption where the template puts it. top: the upper edge of the captions."""
    runs, weight = _runs(caption, plan), int(plan.get("caption_weight") or 900)
    right, width = max(40, right_margin(plan)), int(plan.get("width", 1080))
    room = max(200, width - LEFT - right)
    x = LEFT + room / 2 - sum(_width(t, weight, s) for t, _, s in runs) / 2
    line = top + PAD_Y + RISE * max((s for _, _, s in runs), default=0)
    placed: list[Word] = []
    for text, marked, size in runs:
        placed += [Word(m.group(), x + _width(text[:m.start()], weight, size), line, size, weight, marked) for m in re.finditer(r"\S+", text)]
        x += _width(text, weight, size)
    return placed


def box_of(caption: dict[str, Any], plan: dict[str, Any], top: int) -> dict[str, int]:
    """The outer edges of one caption, its small margin included."""
    runs, weight = _runs(caption, plan), int(plan.get("caption_weight") or 900)
    wide = sum(_width(t, weight, s) for t, _, s in runs) + 2 * PAD_X
    room = max(200, int(plan.get("width", 1080)) - LEFT - max(40, right_margin(plan)))
    middle, tall = LEFT + room / 2, max((s for _, _, s in runs), default=0) * LINE + 2 * PAD_Y
    return {"x0": _half_up(middle - wide / 2), "y0": top, "x1": _half_up(middle + wide / 2), "y1": top + math.ceil(tall)}


def letters_of(word: Word) -> Letters:
    """The inside of the strokes of a word, and a narrow ring of ground around them, as two masks."""
    font = font_of(word.weight, word.size)
    x0, y0, x1, y1 = font.getbbox(word.text, anchor="ls")
    left, top = math.floor(word.x) + int(x0) - AROUND, math.floor(word.y) + int(y0) - AROUND
    size = (int(x1 - x0) + 2 * AROUND, int(y1 - y0) + 2 * AROUND)
    drawn = np.zeros(size[::-1], np.uint8)
    for n, letter in enumerate(word.text):
        at = word.x - left + font.getlength(word.text[:n + 1]) - font.getlength(letter) + SPACING * n
        one = Image.new("L", size, 0)
        ImageDraw.Draw(one).text((at, word.y - top), letter, font=font, fill=255, anchor="ls")
        drawn = np.maximum(drawn, np.asarray(one))
    image = Image.fromarray(drawn)
    solid = drawn > 200
    inside = np.asarray(image.filter(ImageFilter.MinFilter(3))) > 200
    near, far = (np.asarray(image.filter(ImageFilter.MaxFilter(n))) > 60 for n in (5, 13))
    return Letters(left, top, inside if inside.sum() > 0.25 * solid.sum() else solid, far & ~near)


def look_for(picture: np.ndarray, letters: Letters, colour: np.ndarray, top: int, at: tuple[int, int] = (0, 0),
             reach: int = 0) -> tuple[float, float, tuple[int, int]]:
    """The best match of a word near its place: how much more of its colour lies in the strokes than right around them, how
    bright the strokes are (both 0 to 1), and how far off it stands. top: the line of the video the picture starts with."""
    height, width = letters.core.shape
    y0, x0 = letters.top - top + at[1] - reach, letters.left + at[0] - reach
    y1, x1 = y0 + height + 2 * reach, x0 + width + 2 * reach
    part = np.zeros((y1 - y0, x1 - x0, 3), np.float32)
    inside = picture[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
    if not inside.size:
        return -1.0, 0.0, at
    part[max(0, -y0):max(0, -y0) + inside.shape[0], max(0, -x0):max(0, -x0) + inside.shape[1]] = inside
    like = np.clip(1.0 - np.abs(part - colour).max(-1) / SAME, 0.0, 1.0).ravel()
    steps = np.arange(2 * reach + 1)
    moves = (steps[:, None] * part.shape[1] + steps[None, :]).ravel()
    strokes, ground = (np.flatnonzero(np.pad(mask, ((0, 2 * reach), (0, 2 * reach)))) for mask in (letters.core, letters.ring))
    scores = like[strokes[None, :] + moves[:, None]].mean(1) - like[ground[None, :] + moves[:, None]].mean(1)
    best = int(np.argmax(scores))
    bright = float(np.median(part.max(-1).ravel()[strokes + moves[best]])) / max(1.0, float(colour.max()))
    down, right = divmod(best, 2 * reach + 1)
    return float(scores[best]), bright, (at[0] - reach + right, at[1] - reach + down)


def shown_at(plan: dict[str, Any], frame: int) -> int | None:
    """The caption that stands whole on this frame, by the rules of the template: the first that fits, none on the end card."""
    fps, now = int(plan.get("fps", 30)), frame / int(plan.get("fps", 30))
    card = plan.get("end_cta")
    if isinstance(card, dict) and card.get("enabled", True) and card.get("mode") == "end_card" and frame >= screen_place.frame_at(card.get("start_s", 1e9), fps):
        return None
    index = next((i for i, c in enumerate(plan.get("captions") or []) if isinstance(c, dict) and float(c["t0"]) <= now < float(c["t1"])), None)
    shots = plan.get("shots") or []
    if index is None or not shots:
        return index
    shot = screen_place.shot_at(shots, frame, fps)
    if shot.get("kind") != "raw_vs_edited_wipe":
        return index
    return index if (now - float(shot["t0"])) / max(0.1, float(shot["t1"]) - float(shot["t0"])) >= WIPE_DONE else None


def frames_to_check(plan: dict[str, Any], fade_frames: int) -> dict[int, list[int]]:
    """For every caption the frames on which it has to stand there in full. Empty: nobody ever gets to read it."""
    fps = int(plan.get("fps", 30))
    found: dict[int, list[int]] = {}
    for i, caption in enumerate(plan.get("captions") or []):
        if isinstance(caption, dict) and str(caption.get("text", "")).strip():
            first = screen_place.frame_at(caption["t0"], fps) + fade_frames
            last = math.ceil(float(caption["t1"]) * fps - 1e-6)
            found[i] = [f for f in range(first, last) if shown_at(plan, f) == i]
    return found


@lru_cache(maxsize=1024)
def _can_draw(letter: str) -> bool:
    """Whether Inter has this letter. The browser would take another font for it, and nobody could look for it."""
    font = font_of(900, 40)
    return letter.isspace() or bytes(font.getmask(letter)) != bytes(font.getmask("\U0010ffff"))


def cannot_draw(text: str) -> str:
    """The letters of a text that the font does not have."""
    return "".join(sorted({c for c in text if not _can_draw(c)}))


def strange_letters(plan: dict[str, Any]) -> list[str]:
    captions = [(i, str(c.get("text", ""))) for i, c in enumerate(plan.get("captions") or []) if isinstance(c, dict)]
    odd = [(i, cannot_draw(text)) for i, text in captions]
    return [f"captions[{i}]: the font of the captions has no {letters!r}. Leave it out." for i, letters in odd if letters]


def never_readable(plan: dict[str, Any], fade_frames: int) -> list[str]:
    """Captions nobody ever sees whole. The check after the render could not look at them."""
    captions = plan.get("captions") or []
    return [f"captions[{i}] ({str(captions[i]['text'])!r}, {float(captions[i]['t0']):.3f} to {float(captions[i]['t1']):.3f}s) is never whole on the "
            f"picture: it has to stand longer than {fade_frames} frames, not behind another caption, the end card or a wipe."
            for i, frames in frames_to_check(plan, fade_frames).items() if not frames]


def _band(mp4: Path, wanted: set[int], top: int, height: int, width: int) -> Iterator[tuple[int, np.ndarray]]:
    """The stretch of the picture with the captions, for the wanted frames only."""
    size = width * height * 3
    command = ["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"crop={width}:{height}:0:{top}", "-frames:v", str(max(wanted) + 1),
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL) as reader:
        assert reader.stdout is not None and reader.stderr is not None
        for frame in range(max(wanted) + 1):
            raw = reader.stdout.read(size)
            if len(raw) < size:
                break
            if frame in wanted:
                yield frame, np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(np.float32)
        reader.stdout.close()
        trouble = reader.stderr.read().decode("utf-8", "replace").strip()
    if reader.returncode not in (0, None) and trouble:
        raise RuntimeError(f"Captions: {mp4.name} cannot be read: {trouble[-500:]}")


class _Watch:
    """One word through all pictures of its caption."""

    def __init__(self, word: Word, colour: np.ndarray) -> None:
        self.word, self.colour, self.letters = word, colour, letters_of(word)
        self.at: tuple[int, int] | None = None
        self.seen = 0

    def look(self, picture: np.ndarray, top: int) -> tuple[float, float]:
        score, bright, at = look_for(picture, self.letters, self.colour, top, self.at or (0, 0), 0 if self.at else SEARCH)
        if self.at and score < THERE:  # a caption that is still coming to rest stands a pixel or two off
            score, bright, at = look_for(picture, self.letters, self.colour, top, self.at, 2)
        self.at, self.seen = (at if score >= THERE else self.at), self.seen + 1
        return score, bright


def look_at_captions(mp4: Path, plan: dict[str, Any], top: int, fade_frames: int, least_strength: float) -> dict[str, Any]:
    """Look at every caption on every picture it stands on. failed: where a word is missing or not in full strength."""
    fps, width, height = int(plan.get("fps", 30)), int(plan.get("width", 1080)), int(plan.get("height", 1920))
    captions, theme = plan.get("captions") or [], plan.get("theme") or {}
    plain, key = (hex_rgb(theme.get(name), default) for name, default in COLOURS.items())
    frames = {i: found for i, found in frames_to_check(plan, fade_frames).items() if found}
    owner = {frame: i for i, found in frames.items() for frame in found}
    if not owner:
        return {"captions": [], "frames": 0, "least_match": None, "least_strength": None, "failed": [], "cut_short": []}
    watches = {i: [_Watch(w, key if w.marked else plain) for w in words_of(captions[i], plan, top)] for i in frames}
    letters = [w.letters for found in watches.values() for w in found]
    y0 = max(0, min(m.top for m in letters) - SEARCH - 2) // 2 * 2
    y1 = min(height, max(m.top + m.core.shape[0] for m in letters) + SEARCH + 2)
    looked: list[int] = []
    matches: list[float] = []
    strengths: list[float] = []
    failed: list[dict[str, Any]] = []
    for frame, picture in _band(mp4, set(owner), y0, max(2, (y1 - y0) // 2 * 2), width):
        i = owner[frame]
        looked.append(frame)
        if sum(f["caption_idx"] == i for f in failed) >= GIVE_UP:
            continue
        found = [(watch.word.text, *watch.look(picture, y0)) for watch in watches[i]]
        matches.append(min(score for _, score, _ in found))
        strengths.append(min(bright for _, _, bright in found))
        weak = [(text, score, bright) for text, score, bright in found if score < THERE or bright < least_strength]
        if weak:
            word, score, bright = min(weak, key=lambda one: one[1])
            failed.append({"caption_idx": i, "text": str(captions[i]["text"]), "frame": frame, "time_s": round(frame / fps, 3),
                           "words": [text for text, _, _ in weak], "word": word, "match": round(score, 3), "strength": round(bright, 3)})
    return {"captions": sorted(frames), "frames": len(looked), "failed": failed,
            "least_match": round(min(matches), 3) if matches else None, "least_strength": round(min(strengths), 3) if strengths else None,
            "cut_short": sorted(i for i, wanted in frames.items() if not set(wanted) <= set(looked))}
