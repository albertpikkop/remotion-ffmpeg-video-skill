"""Where every word stands on the picture.

All positions are worked out here, once, with the font files the template draws with. The template only places what
this module says, so the safe-area check measures exactly what the viewer sees.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Any, NamedTuple

from PIL import ImageFont

FONT_DIR = Path(__file__).resolve().parent / "template" / "public" / "fonts"
TEXT_FONT = FONT_DIR / "Inter-Black.ttf"
NOTE_FONT = FONT_DIR / "Inter-Bold.ttf"
MEASURE_PX = 200  # widths are measured once at this size and scaled
TRACKING = -0.01  # the heavy type is set a little tighter; the template uses the same number
MORE_SPACE = 0.07  # added between two words, in font sizes: the outlines of both eat into the gap
EDGE = 0.062  # the outline round a letter, in font sizes; the template uses the same number
LINE_STEP = 1.07  # baseline to baseline, in font sizes
FEWER_LINES_BONUS = 0.95  # an extra line has to buy at least this much more size
SPLIT_KEY_COST = 0.75  # breaking a key phrase ("system design") over two lines costs this much
TALLEST = "hlbdgpq"
ALIGNS = ("left", "center")
VALIGNS = ("top", "middle", "bottom")
STACK_STEP = 1.36  # line to line in a stack, in font sizes
MARKER_SIDE, MARKER_ROOM = 0.64, 1.0  # the little box before a stacked word, and the room it takes, in font sizes
COLUMN_GAP = 0.7  # between the two columns of a stack, in font sizes


class Box(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float


@lru_cache(maxsize=None)
def font_at_measure(path: Path) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), MEASURE_PX, layout_engine=ImageFont.Layout.BASIC)


def tracking(font: Path) -> float:
    return TRACKING if font == TEXT_FONT else 0.0


@lru_cache(maxsize=None)
def text_width(text: str, font: Path = TEXT_FONT) -> float:
    """Width of the text at font size 1."""
    return font_at_measure(font).getlength(text) / MEASURE_PX + tracking(font) * len(text)


@lru_cache(maxsize=None)
def ink_box(text: str, font: Path = TEXT_FONT) -> tuple[float, float, float, float]:
    """The drawn letters around their starting point, at font size 1: left, top, right, bottom."""
    left, top, right, bottom = font_at_measure(font).getbbox(text, anchor="ls")
    return left / MEASURE_PX, top / MEASURE_PX, right / MEASURE_PX + tracking(font) * (len(text) - 1), bottom / MEASURE_PX


@lru_cache(maxsize=None)
def _overhang(text: str) -> tuple[float, float]:
    """How far the drawn letters stick out left of their start and right of their end, at font size 1 ("j" does)."""
    left, _, right, _ = ink_box(text)
    return max(0.0, -left), max(0.0, right - text_width(text))


def heights(font: Path = TEXT_FONT, sample: str = TALLEST) -> tuple[float, float]:
    """How far the sample rises above and hangs below its baseline, at font size 1."""
    _, top, _, bottom = ink_box(sample, font)
    return -top, max(0.0, bottom)


def _block_height(lines: int, size: float) -> float:
    rise, hang = heights()
    return size * (rise + hang + LINE_STEP * (lines - 1))


def _word_gap() -> float:
    return text_width(" ") + MORE_SPACE


def _line_width(texts: list[str]) -> float:
    gaps = _word_gap() * (len(texts) - 1)
    return sum(text_width(t) for t in texts) + gaps + _overhang(texts[0])[0] + _overhang(texts[-1])[1]


def fit_lines(words: list[str], width: float, height: float, max_size: float, max_lines: int,
              keys: list[bool] | None = None, breaks: list[int] | None = None) -> tuple[float, list[range]]:
    """Largest type that fits the box, with even lines and key phrases kept whole. Returns the size and each line's words.

    breaks: the plan's own line ends (index of the first word of every new line); then only the size is worked out.
    """
    def lines_of(cuts: tuple[int, ...]) -> list[range]:
        edges = (0, *cuts, len(words))
        return [range(a, b) for a, b in zip(edges, edges[1:])]

    def size_of(lines: list[range]) -> tuple[float, list[float]]:
        widths = [_line_width([words[i] for i in ln]) for ln in lines]
        return min(max_size, width / max(widths), height / _block_height(len(lines), 1.0)), widths

    if breaks:
        lines = lines_of(tuple(breaks))
        return float(int(size_of(lines)[0])), lines
    keyed = keys or [False] * len(words)
    best: tuple[float, float, float, list[range]] | None = None
    for count in range(1, min(max_lines, len(words)) + 1):
        for cuts in combinations(range(1, len(words)), count - 1):
            lines = lines_of(cuts)
            size, widths = size_of(lines)
            split_keys = sum(1 for c in cuts if keyed[c - 1] and keyed[c])
            score = size * FEWER_LINES_BONUS ** (count - 1) * SPLIT_KEY_COST ** split_keys
            uneven = max(widths) - min(widths)
            if best is None or (round(score, 1), -uneven) > (round(best[0], 1), -best[1]):
                best = (score, uneven, size, lines)
    assert best is not None
    return float(int(best[2])), best[3]


def _line_places(texts: list[str], size: float, box: Box, align: str) -> list[float]:
    """The starting point of every word of one line."""
    spare = box.x1 - box.x0 - _line_width(texts) * size
    x = box.x0 + _overhang(texts[0])[0] * size + (spare / 2 if align == "center" else 0.0)
    places = []
    for text in texts:
        places.append(round(x, 1))
        x += (text_width(text) + _word_gap()) * size
    return places


def place_words(words: list[dict[str, Any]], box: Box, max_size: float, max_lines: int, align: str = "left",
                valign: str = "middle") -> list[dict[str, Any]]:
    """Every word with its place and its size."""
    texts = [str(w["text"]) for w in words]
    breaks = [i + 1 for i, w in enumerate(words[:-1]) if w.get("br")]
    size, lines = fit_lines(texts, box.x1 - box.x0, box.y1 - box.y0, max_size, max_lines,
                            [bool(w.get("key", False)) for w in words], breaks)
    slack = max(0.0, box.y1 - box.y0 - _block_height(len(lines), size))
    top = box.y0 + slack * {"top": 0.0, "middle": 0.5, "bottom": 1.0}[valign]
    rise, _ = heights()
    placed: list[dict[str, Any]] = []
    for row, line in enumerate(lines):
        baseline = round(top + size * (rise + LINE_STEP * row), 1)
        for i, x in zip(line, _line_places([texts[i] for i in line], size, box, align)):
            placed.append({"x": x, "y": baseline, "size": size, "text": texts[i], "t": float(words[i]["t"]),
                           "key": bool(words[i].get("key", False)), "tone": words[i].get("tone")})
    return placed


def place_stack(items: list[dict[str, Any]], box: Box, max_size: float, valign: str = "middle", boxes: bool = True,
                columns: int = 1, align: str = "left") -> list[dict[str, Any]]:
    """Short words under each other, each with a little box before it, or without (boxes False). Both can be ticked.

    In columns they read like text: left to right, then the next line. Every column is as wide as its longest word.
    """
    rise, hang = heights()
    marked = boxes or any(i.get("tick_t") is not None for i in items)  # a tick needs its room, with and without a box
    room = MARKER_ROOM if marked else 0.0
    texts = [str(i["text"]) for i in items]
    wide = [max(text_width(t) + _overhang(t)[1] for t in texts[c::columns]) + room for c in range(min(columns, len(texts)))]
    starts = [sum(wide[:c]) + COLUMN_GAP * c for c in range(len(wide))]
    tall = rise + hang + STACK_STEP * ((len(texts) - 1) // len(wide))
    size = float(int(min(max_size, (box.x1 - box.x0) / (starts[-1] + wide[-1]), (box.y1 - box.y0) / tall)))
    slack = max(0.0, box.y1 - box.y0 - tall * size)
    first = box.y0 + slack * {"top": 0.0, "middle": 0.5, "bottom": 1.0}[valign] + rise * size
    margin = (box.x1 - box.x0 - (starts[-1] + wide[-1]) * size) / 2 if align == "center" else 0.0
    side = round(MARKER_SIDE * size, 1)
    middle = heights(TEXT_FONT, "H")[0] / 2
    out = []
    for n, item in enumerate(items):
        row, column = divmod(n, len(wide))
        x, y = box.x0 + margin + starts[column] * size, round(first + row * STACK_STEP * size, 1)
        marker = {"x": round(x + side * 0.09, 1), "y": round(y - middle * size - side / 2, 1), "side": side, "boxed": boxes}
        out.append({"x": round(x + room * size, 1), "y": y, "size": size, "text": texts[n], "t": float(item["t"]),
                    "key": bool(item.get("key", False)), "tone": item.get("tone"),
                    **({"tick_t": float(item["tick_t"])} if item.get("tick_t") is not None else {}),
                    **({"marker": marker} if marked else {})})
    return out
