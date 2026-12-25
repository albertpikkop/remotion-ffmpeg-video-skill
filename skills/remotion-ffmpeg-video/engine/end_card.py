"""The words of the last card: worked out before the render, and looked for in the finished video.

The numbers are the ones of the template: EndCard.tsx draws the dark card, section 9 of Reel.tsx the other three.
Words, logo and arrow have to stay clear of the edges. The colour of a card may run to the rim.
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import Any, Iterator, NamedTuple

import numpy as np
from PIL import Image

import screen_place
from caption_letters import HEX, font_of, hex_rgb, split_marked

ASCENT, DESCENT = 0.96875, 0.2412  # of Inter, in font sizes: how a browser places a line of it
DARK_LEFT, DARK_TOP, DARK_LOGO = 65, 330, 330
BIG_TAGLINE = 80
ARROW, ARROW_GAP, ARROW_BOB = (64, 84), 34, 9
LEAST_S = 4.0  # so long the last card of an ad stands
GROUND_NEAR = 12  # of 255: so far the colour of the dark card may be off after the video was packed
LIGHT_GROUND_NEAR = 40  # the light card is a gradient from white through its colour to cream: its middle value is further off
LOOK_EVERY_S = 0.25  # its words are looked for this often, once they have come up
WORDS_UP_S = 0.5
FADE_IN = 6  # frames in which the light full card comes up; the dark one covers everything from its first frame
MARK_PAD, MARK_RISE = 14, 2  # what a highlighted word of the light cards gets on both sides, and above and below

HARD_EDGE = 60  # of 255, from one pixel to the next: letters have such edges, a soft gradient has none
NEAR = 14  # pixels a letter may stand away from where it was worked out
LEAST_SHARE = 0.02  # of the area of a part has to be such edges (letters reach 0.05 and more), otherwise it is not there
STRAY = 40  # so many edges somewhere else are no compression noise: something stands where nobody worked it out
SAME, LEAST_GROUND = 40, 0.25  # of 255, and a share: so much of a line has to show the colour of a small card, not footage
PAPER, INK, MUTED, HIGHLIGHT = "#f6f2e9", "#18181b", "#524e46", "#ffe56b"  # the usual colours of the template
READABLE = 130  # of 255: letters and what they stand on differ at least this much in one of the three colours


class Part(NamedTuple):
    name: str
    x0: float
    y0: float
    x1: float
    y1: float
    field: bool = False  # a coloured field or a bar: it is drawn, but it may come nearer to the rim than words
    ground: tuple[str, ...] = ()  # the colours a line of a small card stands on: under that card there is footage, which has edges too


class Style(NamedTuple):
    size: int
    weight: int
    spacing: float = 0.0  # between letters, in pixels
    word_space: float = 0.0  # added to every space, in pixels
    leading: float = 0.0  # height of a line in pixels, 0: as the font asks for it


def _half_up(value: float) -> int:
    return math.floor(value + 0.5)


def _leading(style: Style) -> float:
    return style.leading or _half_up(ASCENT * style.size) + _half_up(DESCENT * style.size)


def _width(text: str, style: Style) -> float:
    return font_of(style.weight, style.size).getlength(text) + style.spacing * len(text) + style.word_space * text.count(" ")


def _wrap(text: str, style: Style, room: float) -> list[str]:
    """As a browser does it: as many words as fit on a line, then the next one."""
    lines: list[str] = []
    for word in text.split():
        longer = f"{lines[-1]} {word}" if lines else word
        lines = [*lines[:-1], longer] if lines and _width(longer, style) <= room else [*lines, word]
    return lines


def _balanced(text: str, style: Style, room: float) -> list[str]:
    """The same number of lines, as even as they can be."""
    lines, narrow, wide = _wrap(text, style, room), 0.0, room
    while wide - narrow > 1:
        middle = (narrow + wide) / 2
        tried = _wrap(text, style, middle)
        fits = len(tried) <= len(lines) and max((_width(t, style) for t in tried), default=0.0) <= middle
        narrow, wide, lines = (narrow, middle, tried) if fits else (middle, wide, lines)
    return lines


def _drawn(name: str, text: str, style: Style, x: float, top: float) -> Part:
    """The ink of one line. top: the upper edge of its line."""
    baseline = top + (_leading(style) - (ASCENT + DESCENT) * style.size) / 2 + ASCENT * style.size
    left, up, right, down = font_of(style.weight, style.size).getbbox(text, anchor="ls")
    more = style.spacing * max(0, len(text) - 1) + style.word_space * text.count(" ")
    return Part(name, x + left, baseline + up, x + right + more, baseline + down)


def _asked(card: dict[str, Any], key: str, default: Any = None) -> Any:
    """A setting of the card, in the plan's way of writing it or in the template's."""
    first, *rest = key.split("_")
    value = card.get(key, card.get(first + "".join(word.title() for word in rest)))
    return default if value is None else value


def _plain(text: Any) -> str:
    return str(text or "").replace("==", "")


# ---------- the four cards ----------

def _dark(card: dict[str, Any], size: tuple[int, int], logo_ratio: float | None) -> list[Part]:
    room, y = size[0] - 2 * DARK_LEFT, float(DARK_TOP)
    parts: list[Part] = []
    if logo_ratio is not None:
        wide = float(_asked(card, "logo_width", DARK_LOGO))
        parts, y = [Part("logo", DARK_LEFT, y, DARK_LEFT + wide, y + wide * logo_ratio)], y + wide * logo_ratio

    def add(name: str, lines: list[str], style: Style, above: float) -> None:
        nonlocal parts, y
        parts = [*parts, *(_drawn(name, line, style, DARK_LEFT, y + above + n * style.leading) for n, line in enumerate(lines))]
        y += above + len(lines) * style.leading

    tagline, px = _plain(card.get("tagline")), int(_asked(card, "tagline_size", BIG_TAGLINE))
    if tagline.strip():
        small = px < BIG_TAGLINE
        style = Style(px, 900, 0.0 if small else -0.02 * px, 0.06 * px if small else 0.0, 1.1 * px)
        add("tagline", [line for part in tagline.split("\n") for line in _wrap(part, style, room)], style, _half_up(px * 0.55))
    title = int(_asked(card, "title_size", 104 if tagline.strip() else 120))
    style = Style(title, 900, -0.02 * title, 0.0, 1.04 * title)
    add("title", _balanced(_plain(card.get("title")), style, room), style, 58 if tagline.strip() and px >= BIG_TAGLINE else 84)
    if card.get("sub"):
        style = Style(42, 700, 0.0, 0.0, 1.25 * 42)
        add("sub", _wrap(str(card["sub"]), style, room), style, 34)
    return [*parts, *_last_line(card, y + 60, room)]


def _last_line(card: dict[str, Any], y: float, room: float) -> list[Part]:
    """What to press, and the arrow beside it."""
    button = _asked(card, "button", True)
    pad_x, pad_y = (46, 24) if button else (0, 0)
    style = Style(46 if button else 58, 800)
    free = room - ARROW_GAP - ARROW[0] - 2 * pad_x
    lines = _wrap(str(_asked(card, "url", card.get("handle") or "")), style, free)
    wide = max((_width(line, style) for line in lines), default=0.0) if len(lines) < 2 else free
    tall = len(lines) * _leading(style) + 2 * pad_y
    row = max(float(ARROW[1]), tall)
    first = y + (row - tall) / 2 + pad_y
    x = DARK_LEFT + wide + 2 * pad_x + ARROW_GAP
    middle = y + row / 2
    field = [Part("button", DARK_LEFT, first - pad_y, x - ARROW_GAP, first - pad_y + tall, True)] if button else []
    return [*field, *(_drawn("url", line, style, DARK_LEFT + pad_x, first + n * _leading(style)) for n, line in enumerate(lines)),
            Part("arrow", x + 3, middle - ARROW[1] / 2 - ARROW_BOB, x + ARROW[0] - 3, middle + ARROW[1] / 2 - 3 + ARROW_BOB)]


def _centred(name: str, text: str, style: Style, middle: float, top: float, extra: float = 0.0) -> Part:
    """extra: what the coloured fields behind highlighted words add to the line."""
    line = _drawn(name, text, style, middle - (_width(text, style) + extra) / 2, top)
    return line._replace(x1=line.x1 + extra)


def _behind_marks(line: Part, style: Style, top: float) -> Part:
    """Where the coloured fields behind highlighted words may be: they are higher than the letters. top: the upper edge of the line."""
    tall = (ASCENT + DESCENT) * style.size
    first = top + (_leading(style) - tall) / 2
    return Part("marks", line.x0, first - MARK_RISE, line.x1, first + tall + MARK_RISE, True)


def _field(name: str, text: str, style: Style, middle: float, top: float, pad_x: float, pad_y: float) -> Part:
    """The coloured field behind a line of words. top: its own upper edge."""
    half = _width(text, style) / 2 + pad_x
    return Part(name, middle - half, top, middle + half, top + _leading(style) + 2 * pad_y, True)


def _marks(card: dict[str, Any], text: str) -> float:
    """Room the coloured fields behind highlighted words of a line take on top of the letters."""
    marked = [run for run, on in split_marked(str(card.get("title", "")), card.get("highlights")) if on]
    return 2.0 * MARK_PAD * sum(any(word in text for word in run.split()[:1]) for run in marked)


def _light(card: dict[str, Any], size: tuple[int, int], logo_ratio: float | None) -> list[Part]:
    """The centred card, at the very end of its slow growth: 2.5 per cent larger and 8 pixels higher."""
    room, middle = size[0] - 144.0, size[0] / 2
    parts: list[Part] = []
    y = 0.0
    if logo_ratio is not None:
        wide = float(_asked(card, "logo_width", 460))
        parts, y = [Part("logo", middle - wide / 2, 0.0, middle + wide / 2, wide * logo_ratio)], wide * logo_ratio + 42
    parts, y = [*parts, Part("bar", middle - 300, y, middle + 300, y + 7, True)], y + 7 + 42

    def add(name: str, lines: list[str], style: Style, above: float, pad: tuple[int, int] = (0, 0), below: float = 0.0) -> None:
        nonlocal parts, y
        tall = _leading(style)
        field = [_field(f"{name} field", lines[0], style, middle, y + above, *pad)] if pad[0] else []
        tops = [y + above + pad[1] + n * tall for n in range(len(lines))]
        marks = [_marks(card, line) if name == "title" else 0.0 for line in lines]
        written = [_centred(name, line, style, middle, top, extra) for line, top, extra in zip(lines, tops, marks)]
        parts = [*parts, *field, *(_behind_marks(line, style, top) for line, top, extra in zip(written, tops, marks) if extra), *written]
        y += above + 2 * pad[1] + len(lines) * tall + below

    if card.get("badge"):
        add("badge", [str(card["badge"]).upper()], Style(28, 900, 2.2), 0, (24, 8), 22)
    title = Style(72, 900, -1.2, 0.0, 1.12 * 72)
    add("title", _wrap(_plain(card.get("title")), title, room - _marks(card, _plain(card.get("title")))), title, 0)
    if card.get("sub"):
        style = Style(34, 700, 0.0, 0.0, 1.2 * 34)
        add("sub", _wrap(str(card["sub"]), style, room), style, 18)
    if card.get("url") or card.get("handle"):
        add("url", [str(_asked(card, "url", card.get("handle")))], Style(44, 900, -0.4), 40, (46, 18))
    if card.get("phone"):
        add("phone", [str(card["phone"])], Style(34, 800), 22)
    grown, top = 1.025, size[1] / 2 - 8
    return [Part(p.name, middle + (p.x0 - middle) * grown, top + (p.y0 - y / 2) * grown, middle + (p.x1 - middle) * grown,
                 top + (p.y1 - y / 2) * grown, p.field) for p in parts]


def _pill(card: dict[str, Any], size: tuple[int, int], top: float, theme: dict[str, Any]) -> list[Part]:
    middle, title, url = size[0] / 2, Style(50, 900, 0.0, 0.0, 1.12 * 50), str(_asked(card, "url", card.get("handle") or ""))
    text, marks = _plain(card.get("title")), theme.get("highlight") or HIGHLIGHT
    paper, accent = _asked(card, "bg_color", theme.get("paper") or PAPER), _asked(card, "accent_color", marks)
    parts = [_centred("title", text, title, middle, top + 21, _marks(card, text))._replace(ground=(paper, marks))]
    low = [_centred("url", url, Style(34, 900), middle, top + 21 + title.leading + 12 + 6)._replace(ground=(accent,))] if url else []
    return [*parts, *low]


def _top_strip(card: dict[str, Any], size: tuple[int, int], top: float, theme: dict[str, Any]) -> list[Part]:
    middle, y, parts = size[0] / 2, top + 23.0, []
    paper, marks = theme.get("paper") or PAPER, theme.get("highlight") or HIGHLIGHT
    if card.get("badge"):
        style = Style(26, 900, 2.0)
        badge = _centred("badge", str(card["badge"]).upper(), style, middle, y + 6)._replace(ground=(theme.get("ink") or INK,))
        parts, y = [badge], y + _leading(style) + 12 + 10
    text, title = _plain(card.get("title")), Style(52, 900, 0.0, 0.0, 1.14 * 52)
    parts, y = [*parts, _centred("title", text, title, middle, y, _marks(card, text))._replace(ground=(paper, marks))], y + title.leading
    for name, style, above in (("phone", Style(40, 900, -0.4), 12), ("handle", Style(31, 700), 7)):
        if card.get(name):
            parts, y = [*parts, _centred(name, str(card[name]), style, middle, y + above)._replace(ground=(paper,))], y + above + _leading(style)
    return parts


# ---------- for the checks ----------

def card_of(plan: dict[str, Any]) -> dict[str, Any] | None:
    card = plan.get("end_cta")
    return card if isinstance(card, dict) and card.get("enabled", True) and str(card.get("title", "")).strip() else None


def is_full_card(plan: dict[str, Any]) -> bool:
    card = card_of(plan)
    return card is not None and str(card.get("mode", "top_card")) == "end_card"


def covers_from(plan: dict[str, Any]) -> int | None:
    """The first frame on which the full card covers the whole picture. None: the plan has no full card."""
    card = card_of(plan)
    if card is None or not is_full_card(plan):
        return None
    start = screen_place.frame_at(card["start_s"], int(plan.get("fps", 30)))
    return start if str(card.get("style", "light")) == "dark" else start + FADE_IN


def footage_until(plan: dict[str, Any]) -> int | None:
    """The first frame without footage under a full card: not before the card covers everything, or it comes up over black."""
    return covers_from(plan)


def timing(plan: dict[str, Any]) -> dict[str, int]:
    """Both numbers for the template. It draws by them and has no rule of its own, so the plan check can judge them."""
    covers = covers_from(plan)
    return {} if covers is None else {"coversFrame": covers, "footageUntil": footage_until(plan)}


def logo_path(plan: dict[str, Any]) -> str | None:
    """The logo the template takes for a full card: its own, else the one in the corner, else the light one of the large words."""
    card, corner, panel = card_of(plan), plan.get("brand_logo"), plan.get("headline_panel")
    if card is None or not is_full_card(plan):
        return None
    if card.get("logo_path"):
        return str(card["logo_path"])
    if isinstance(corner, dict) and corner.get("enabled", False) and corner.get("path"):
        return str(corner["path"])
    large = panel.get("logo") if isinstance(panel, dict) and panel.get("enabled", False) and str(card.get("style")) == "dark" else None
    return str(large["path"]) if isinstance(large, dict) and large.get("path") else None


def picture_ratio(logo: Path) -> float:
    """Height by width of a logo file."""
    if logo.suffix.lower() != ".svg":
        with Image.open(logo) as picture:
            return picture.height / picture.width
    tag = re.search(r"<svg\b[^>]*>", logo.read_text(encoding="utf-8", errors="replace"), re.S)
    found = {k: v for k, v in re.findall(r'\b(width|height|viewBox)\s*=\s*["\']([^"\']+)["\']', tag.group() if tag else "")}
    box = [float(v) for v in re.split(r"[\s,]+", found.get("viewBox", "").strip()) if v]
    numbers = [re.match(r"\s*([\d.]+)\s*(?:px)?\s*\Z", found.get(k, "")) for k in ("width", "height")]
    wide, tall = (float(n.group(1)) for n in numbers) if all(numbers) else (box[2:4] if len(box) == 4 else (0.0, 0.0))
    if not wide or not tall:
        raise ValueError(f"{logo.name} does not say how large it is: give the <svg> a width and a height, or a viewBox.")
    return tall / wide


def with_logo_size(plan: dict[str, Any], logo: Path | None) -> dict[str, Any]:
    """The plan with the shape of the card's logo written into it (a new plan), so that everything under it can be measured."""
    card = card_of(plan)
    return {**plan, "end_cta": {**card, "logo_ratio": round(picture_ratio(logo), 5)}} if card is not None and logo is not None else plan


def parts_of(plan: dict[str, Any], default_top: float) -> list[Part]:
    """Every line of words of the card, its logo and its arrow. default_top: where the captions stand, for the low card."""
    card, size = card_of(plan), (int(plan.get("width", 1080)), int(plan.get("height", 1920)))
    if card is None:
        return []
    mode = str(card.get("mode", "top_card"))
    if mode == "end_card":
        ratio = (float(card.get("logo_ratio") or 0.0)) if logo_path(plan) else None
        return (_dark if str(card.get("style", "light")) == "dark" else _light)(card, size, ratio)
    if mode == "lower_pill":
        return _pill(card, size, float(card.get("top", default_top)), plan.get("theme") or {})
    return _top_strip(card, size, float(card.get("top", 282)), plan.get("theme") or {})


def _inks(card: dict[str, Any], plan: dict[str, Any]) -> list[tuple[str, Any, Any]]:
    """(line, colour of its letters, colour under them) for every line this card has, as the template picks them."""
    theme, mode = plan.get("theme") or {}, str(card.get("mode", "top_card"))
    paper, ink, muted, marks = (theme.get(k) or usual for k, usual in (("paper", PAPER), ("ink", INK), ("muted", MUTED), ("highlight", HIGHLIGHT)))
    marked = bool(card.get("highlights")) or any("==" in str(card.get(k, "")) for k in ("title", "tagline"))
    if mode == "top_card":
        return [("title", ink, paper), *([("marked words", ink, marks)] if marked else []), *([("badge", marks, ink)] if card.get("badge") else []),
                *([("handle", muted, paper)] if card.get("handle") else [])]
    if mode == "end_card" and str(card.get("style", "light")) == "dark":
        letters, ground, accent = (_asked(card, k, usual) for k, usual in (("text_color", "#FAF1E4"), ("bg_color", "#0E1014"), ("accent_color", "#E78B2F")))
        return [("title", letters, ground), ("the last line and its arrow", ground, accent)]
    letters, ground, accent = (_asked(card, k, usual) for k, usual in (("text_color", ink), ("bg_color", paper), ("accent_color", marks)))
    small = mode == "end_card" and (card.get("sub") or card.get("phone"))
    return [("title", letters, ground), *([("marked words", ink, marks)] if marked else []), *([("sub and phone", muted, ground)] if small else []),
            *([("url", letters, accent)] if card.get("url") or card.get("handle") else [])]


def colour_errors(plan: dict[str, Any]) -> list[str]:
    """Colours of the card that nobody could read, or that the check of the finished video could not look for."""
    card = card_of(plan)
    inks = _inks(card, plan) if card is not None else []
    odd = sorted({str(c) for _, *pair in inks for c in pair if not HEX.match(str(c))})
    if odd:
        return [f"end_cta: {', '.join(odd)} is no colour like #FAF1E4. The words of the card are looked for in exactly their colour."]
    return [f"end_cta ({name}): letters in {letters} cannot be read on {ground}. Take colours that differ more."
            for name, letters, ground in inks if np.abs(hex_rgb(letters) - hex_rgb(ground)).max() < READABLE]


def outside(parts: list[Part], safe: dict[str, int]) -> list[str]:
    return [f"end_cta {p.name} sits at x {p.x0:.0f}-{p.x1:.0f}, y {p.y0:.0f}-{p.y1:.0f}, outside x {safe['x0']}-{safe['x1']}, y {safe['y0']}-{safe['y1']}"
            for p in parts if not p.field and (p.x0 < safe["x0"] - 1 or p.x1 > safe["x1"] + 1 or p.y0 < safe["y0"] - 1 or p.y1 > safe["y1"] + 1)]


def edges_of(parts: list[Part]) -> dict[str, float] | None:
    if not parts:
        return None
    return {"x0": round(min(p.x0 for p in parts), 1), "y0": round(min(p.y0 for p in parts), 1),
            "x1": round(max(p.x1 for p in parts), 1), "y1": round(max(p.y1 for p in parts), 1)}


def _pictures(mp4: Path, frames: list[int], size: tuple[int, int]) -> Iterator[tuple[int, np.ndarray]]:
    """These frames of the video, one after the other. Raises when one is not there."""
    wanted, one = sorted(set(frames)), size[0] * size[1] * 3
    asked = "+".join(f"eq(n\\,{n})" for n in wanted)
    with subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"select={asked}", "-fps_mode", "passthrough", "-frames:v", str(len(wanted)), "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL) as reader:
        assert reader.stdout is not None
        for frame in wanted:
            raw = reader.stdout.read(one)
            if len(raw) != one:
                raise RuntimeError(f"{mp4.name} has no frame {frame}")
            yield frame, np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3).astype(np.int16)


def _hard_edges(picture: np.ndarray) -> np.ndarray:
    found = np.zeros(picture.shape[:2], bool)
    found[:, :-1] |= np.abs(np.diff(picture, axis=1)).max(-1) > HARD_EDGE
    found[:-1] |= np.abs(np.diff(picture, axis=0)).max(-1) > HARD_EDGE
    return found


def _patch(edges: np.ndarray, part: Part, around: int) -> tuple[slice, slice]:
    return (slice(max(0, int(part.y0) - around), max(0, int(part.y1) + around + 1)), slice(max(0, int(part.x0) - around), max(0, int(part.x1) + around + 1)))


def _is_there(picture: np.ndarray, edges: np.ndarray, part: Part) -> bool:
    """Letters in their place from end to end, and on a small card its own colour around them."""
    if part.x0 < 0 or part.y0 < 0 or part.x1 > edges.shape[1] or part.y1 > edges.shape[0]:
        return False
    rows, cols = _patch(edges, part, 0)
    here = edges[rows, cols]
    stretches = 1 if part.name == "logo" else max(1, here.shape[1] // max(1, 2 * here.shape[0]))  # so long that there is a letter in every one
    if here.mean() < LEAST_SHARE or any(piece.mean() < LEAST_SHARE / 2 for piece in np.array_split(here, stretches, axis=1)):
        return False
    like = [np.abs(picture[rows, cols] - hex_rgb(colour)).max(-1) < SAME for colour in part.ground]
    return not like or float(np.logical_or.reduce(like).mean()) >= LEAST_GROUND


def look(mp4: Path, plan: dict[str, Any], default_top: float, frame: int) -> dict[str, Any]:
    """Find every line of the card in the finished video, and on a full card nothing beside them. frame: one near the end."""
    parts = parts_of(plan, default_top)
    if not parts:
        return {"enabled": False, "passed": True, "checked": 0, "violations": []}
    words = [p for p in parts if not p.field]
    try:
        _, picture = next(_pictures(mp4, [frame], (int(plan.get("width", 1080)), int(plan.get("height", 1920)))))
    except (OSError, RuntimeError) as error:
        return {"enabled": True, "passed": False, "checked": 0, "violations": [f"end_cta cannot be looked at: {error}"]}
    wrong = _wrong_with(picture, plan, parts)
    return {"enabled": True, "passed": not wrong, "checked": len(words), "violations": wrong}


def _wrong_with(picture: np.ndarray, plan: dict[str, Any], parts: list[Part]) -> list[str]:
    words = [p for p in parts if not p.field]
    edges = _hard_edges(picture)
    missing = [f"end_cta {p.name} is not in the picture where it belongs (x {p.x0:.0f}-{p.x1:.0f}, y {p.y0:.0f}-{p.y1:.0f})."
               for p in words if not _is_there(picture, edges, p)]
    stray: list[str] = []
    if is_full_card(plan):
        rest = edges.copy()
        for part in parts:
            rest[_patch(rest, part, NEAR)] = False
        if rest.sum() > STRAY:
            ys, xs = np.nonzero(rest)
            stray = [f"end_cta: something stands on the card where nothing was worked out (x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()})."]
    return [*missing, *stray]


def _off_colour(mp4: Path, plan: dict[str, Any], first: int) -> tuple[int, list[int]]:
    """(how many frames were seen, those without the card's own colour as their ground) from the frame on which it covers everything."""
    card = card_of(plan) or {}
    ground, near = hex_rgb(_inks(card, plan)[0][2]), GROUND_NEAR if str(card.get("style", "light")) == "dark" else LIGHT_GROUND_NEAR
    wide, tall = 54, 96
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"select=gte(n\\,{first}),scale={wide}:{tall}:flags=area", "-fps_mode", "passthrough", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, stdin=subprocess.DEVNULL, check=True).stdout
    usual = np.median(np.frombuffer(raw, np.uint8).reshape(-1, wide * tall, 3), axis=1)
    return len(usual), [first + int(n) for n in np.nonzero(np.abs(usual - ground).max(-1) > near)[0]]


def look_through(mp4: Path, plan: dict[str, Any], default_top: float, frames: int) -> dict[str, Any]:
    """The card for as long as it stands, not only at its end: its colour in every frame, and on the dark card its words four times a second.

    frames: how many the video has. The light card grows slowly, its words are in their worked out place only at the end."""
    last = look(mp4, plan, default_top, frames - 2)
    first = covers_from(plan)
    if first is None or not last["passed"]:
        return last
    fps, size = int(plan.get("fps", 30)), (int(plan.get("width", 1080)), int(plan.get("height", 1920)))
    parts, begins = parts_of(plan, default_top), screen_place.frame_at(card_of(plan)["start_s"], fps)
    dark = str(card_of(plan).get("style", "light")) == "dark"
    moments = [begins + round((WORDS_UP_S + n * LOOK_EVERY_S) * fps) for n in range(int(frames / fps / LOOK_EVERY_S) + 1)] if dark else []
    try:
        seen, off = _off_colour(mp4, plan, first)
        gone = [f"at {frame / fps:.2f}s: {said}" for frame, picture in _pictures(mp4, sorted({*(m for m in moments if m < frames - 2), frames - 2}), size)
                for said in _wrong_with(picture, plan, parts)[:1]]
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        return {**last, "passed": False, "violations": [f"end_cta cannot be looked at: {error}"]}
    colour = [f"the last card has not its own colour in {len(off)} frame(s), the first at {off[0] / fps:.2f}s: it is black, or something lies over it."] if off else []
    colour = colour if seen >= frames - first - 1 else [*colour, f"only {seen} of {frames - first} frames of the last card could be seen."]
    return {**last, "passed": not (colour or gone), "looked_at": [m for m in moments if m < frames - 2], "violations": [*colour, *gone]}
