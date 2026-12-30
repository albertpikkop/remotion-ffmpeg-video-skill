"""Large words straight on the picture, beside the speaker or at chest height. The picture itself is never touched.

Every position is worked out in word_layout.py and word_swap.py, once, with the font files the template draws with.
This module reads the plan's "headline_panel", checks it, hands it to the template and looks at the finished video.

Page kinds: "phrase" (the words he says; the last one may be shot away and replaced from his hand, see word_swap.py) and
"stack" (short words under each other with a little box before each, which can be ticked later; a sentence he says
meanwhile may stand in a second box, "words" in "words_box"; "boxes" false leaves the little boxes out and keeps the
ticks, and "columns" 2 or 3 sets the words beside each other so that they read like text).
A small line ("note": the place, the year) stands under the words, right above them with "note_above": size, or anywhere
with "note_at": [x, line, size].
The logo and the offer ("tag") stand where the plan puts them, above or below the words. The offer may change with time
and step aside: "parts" with t0, t1 and text. A shot with "logoInk": "none" goes without logo and offer: a scene in
which his face is in that place.
Every page has its own box, and its own ink: dark letters on a light wall, otherwise white letters with a black outline
(ink_choice.py looks at the footage behind the words). A "bad" word is red and a "good" word is green, both outlined.
"""
from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, NamedTuple

import numpy as np

import end_card
import fact_card_box
import screen_place
import word_swap
from word_layout import ALIGNS, EDGE, NOTE_FONT, TEXT_FONT, TRACKING, VALIGNS, Box, heights, ink_box, place_stack, place_words, text_width

PAGE_KINDS = ("phrase", "stack")
STACK_COLUMNS = (1, 2, 3)
SHOT_KINDS = screen_place.FOOTAGE_KINDS
INK_CHOICES = ("auto", "dark", "light")
LOGO_INKS = ("dark", "light", "none")  # what a shot may ask for; left open, the footage behind the logo decides
NOBODY = "none"  # shots[].faceBox: somebody looked, and there is no face in this scene
INKS: dict[str, dict[str, str | None]] = {
    "dark": {"text": "#0E1014", "key": "#A83F05", "edge": None},
    "light": {"text": "#FFFFFF", "key": "#FFB63D", "edge": "#0B0D10"},
}
TONES = {"bad": "#FF3B30", "good": "#2FD566"}
TONE_EDGE = "#0B0D10"
NOTE_PX = 32.0
NOTE_ROOM = 62.0  # what a small line under the words takes away from their box
NOTE_EDGE = 0.08
GAP = 14  # least room between the words and the logo or the line beside it
TAG_GAP = 40  # least room between the logo and the line beside it
TAG_SIZES = (28.0, 56.0)
NOTE_SIZES = (28.0, 64.0)
NOTE_GAP = 0.36  # between a small line and the words right under it, in sizes of the small line
ALL_THE_TIME = 36000.0  # seconds: the end of an offer that never changes
SIZES = (40.0, 200.0)

DEFAULTS: dict[str, Any] = {
    "look": "plain",
    "text_box": [65, 394, 1015, 640],
    "max_size": 104,
    "min_size": 54,
    "max_lines": 4,
    "align": "left",
    "valign": "middle",
    "face_box": None,  # his face in pixels of the footage: words are refused there. Needed, here or as faceBox in every shot of him
}
KNOWN = {*DEFAULTS, "enabled", "pages", "logo", "tag"}


def is_enabled(plan: dict[str, Any]) -> bool:
    panel = plan.get("headline_panel")
    return isinstance(panel, dict) and bool(panel.get("enabled", False))


def settings(plan: dict[str, Any]) -> dict[str, Any]:
    """The panel settings with every default filled in (a new dict, the plan is not touched)."""
    panel = plan.get("headline_panel") or {}
    return {**DEFAULTS, **{k: v for k, v in panel.items() if k in DEFAULTS}}


def paint(word: dict[str, Any], ink: str) -> dict[str, str | None]:
    """The colour of the letters and of the outline round them."""
    if word.get("tone") in TONES:
        return {"fill": TONES[word["tone"]], "edge": TONE_EDGE}
    look = INKS["dark" if ink == "dark" else "light"]
    return {"fill": look["key" if word.get("key") else "text"], "edge": look["edge"]}


# ---------- layout ----------

def page_box(page: dict[str, Any], cfg: dict[str, Any]) -> Box:
    return Box(*(float(v) for v in page.get("box", cfg["text_box"])))


def layout_page(page: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    box, note, note_at = page_box(page, cfg), str(page.get("note", "")), page.get("note_at")
    room = box._replace(y1=box.y1 - (NOTE_ROOM if note and not note_at and not page.get("note_above") else 0.0))
    size, align, valign = float(page.get("max_size", cfg["max_size"])), str(page.get("align", cfg["align"])), str(page.get("valign", cfg["valign"]))
    out: dict[str, Any] = {"kind": page["kind"], "t0": float(page["t0"]), "t1": float(page["t1"]), "ink": str(page.get("ink", "auto"))}
    lines = int(page.get("max_lines", cfg["max_lines"]))
    if page["kind"] == "stack":
        out = {**out, "items": place_stack(page["items"], room, size, valign, page.get("boxes", True) is not False, page.get("columns", 1), align)}
        if page.get("words"):
            beside = Box(*(float(v) for v in page["words_box"]))
            out = {**out, "words": place_words(page["words"], beside, float(cfg["max_size"]), lines, align, valign)}
    else:
        placed = place_words(word_swap.longest_last_word(page), room, size, lines, align, valign)
        out = {**out, **word_swap.layout(page, placed)}
    if not note:
        return out
    if note_at:
        x, y, px = (float(v) for v in note_at)
        return {**out, "note": {"x": x, "y": y, "size": px, "text": note}}
    words = out.get("items") or out["words"]
    if page.get("note_above"):
        return {**out, "note": _right_above(words, note, float(page["note_above"]), box, align)}
    bottom = max(w["y"] for w in words) + words[0]["size"] * heights()[1]
    return {**out, "note": {"x": box.x0, "y": round(bottom + NOTE_ROOM - NOTE_PX * 0.3, 1), "size": NOTE_PX, "text": note}}


def _right_above(words: list[dict[str, Any]], note: str, px: float, box: Box, align: str) -> dict[str, Any]:
    """A small line straight over the first line of the words, set like them: from the left or in the middle."""
    top = min(w["y"] + ink_box(w["text"])[1] * w["size"] for w in words)
    x = (box.x0 + box.x1 - text_width(note, NOTE_FONT) * px) / 2 if align == "center" else box.x0
    return {"x": round(x, 1), "y": round(top - NOTE_GAP * px - ink_box(note, NOTE_FONT)[3] * px, 1), "size": px, "text": note}


def layout_pages(plan: dict[str, Any]) -> list[dict[str, Any]]:
    cfg = settings(plan)
    return [layout_page(p, cfg) for p in plan["headline_panel"]["pages"]]


def _tag_parts(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The line beside the logo (the offer and the place): what it says, from when to when. Without "parts" the same all the time."""
    tag = plan["headline_panel"].get("tag")
    if not isinstance(tag, dict):
        return []
    parts = tag.get("parts") or [{"text": tag["text"], "t0": 0.0, "t1": ALL_THE_TIME}]
    return [{"text": str(p["text"]), "t0": float(p["t0"]), "t1": float(p["t1"])} for p in parts]


def _plain(text: str) -> str:
    return text.replace("==", "").strip()


def _right_edge(plan: dict[str, Any]) -> float:
    return float(plan.get("width", 1080)) - float(settings(plan)["text_box"][0])


def _drawn_box(text: str, x: float, y: float, size: float, font: Path) -> dict[str, float]:
    left, top, right, bottom = ink_box(text, font)
    return {"x0": x + left * size, "y0": y + top * size, "x1": x + right * size, "y1": y + bottom * size}


def tag_box(plan: dict[str, Any], part: dict[str, Any]) -> dict[str, float]:
    tag, text = plan["headline_panel"]["tag"], _plain(part["text"])
    size = float(tag["size"])
    return _drawn_box(text, _right_edge(plan) - text_width(text, NOTE_FONT) * size, float(tag["y"]), size, NOTE_FONT)


def text_boxes(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The box around every word, note and tick, page by page.

    gone: it is not there any more when the page ends. color: another colour than the ink of the page. edge: its outline.
    """
    boxes: list[dict[str, Any]] = []

    def add(page: int, text: str, x: float, y: float, size: float, font: Path = TEXT_FONT, **more: Any) -> None:
        boxes.append({"page": page, "text": text, "edge": size * EDGE, **_drawn_box(text, x, y, size, font), **more})

    for i, page in enumerate(layout_pages(plan)):
        swapped, words = "swap" in page, page.get("words", [])
        for n, w in enumerate([*words, *page.get("items", [])]):
            colour = {"color": TONES[w["tone"]]} if w.get("tone") in TONES else {}
            gone = {"gone": True} if swapped and n == len(words) - 1 else {}
            add(i, w["text"], w["x"], w["y"], w["size"], key=bool(w["key"]), **colour, **gone)
            if "tick_t" in w:
                m = w["marker"]
                boxes.append({"page": i, "text": f"tick {w['text']}", "edge": 0.0, "key": False, "color": TONES["good"],
                              "x0": m["x"], "y0": m["y"], "x1": m["x"] + m["side"], "y1": m["y"] + m["side"]})
        if swapped:
            new = page["swap"]
            add(i, new["text"], new["x"], new["y"], new["size"], key=False, color=TONES[new["tone"]])
        if "note" in page:
            add(i, page["note"]["text"], page["note"]["x"], page["note"]["y"], page["note"]["size"], NOTE_FONT, key=False, note=True)
    return boxes


# ---------- for the template ----------

def _frame(seconds: float, fps: int) -> int:
    return int(round(float(seconds) * fps))


def panel_props(plan: dict[str, Any], logos: dict[str, str] | None = None) -> dict[str, Any] | None:
    """What the template needs, in its own key style. logos: the file names of the light and the dark logo."""
    if not is_enabled(plan):
        return None
    fps = int(plan.get("fps", 30))

    def drawn(word: dict[str, Any], ink: str) -> dict[str, Any]:
        kept = {k: v for k, v in word.items() if k not in ("t", "tick_t", "key", "tone")}
        tick = {"tickFrame": _frame(word["tick_t"], fps), "tickFill": TONES["good"], "tickEdge": TONE_EDGE} if "tick_t" in word else {}
        return {**kept, **paint(word, ink), **tick, "litFrame": _frame(word["t"], fps)}

    pages = []
    for page, asked in zip(layout_pages(plan), plan["headline_panel"]["pages"]):
        ink = page["ink"]
        swap = {"swap": {**word_swap.props(plan, page, asked, fps), **paint(page["swap"], ink), "shot": paint({}, ink)}} if "swap" in page else {}
        pages.append({"kind": page["kind"], "t0": page["t0"], "t1": page["t1"],
                      **{k: [drawn(w, ink) for w in page[k]] for k in ("words", "items") if k in page},
                      **({"note": {**page["note"], **paint({}, ink)}} if "note" in page else {}), **swap})
    panel = plan["headline_panel"]
    out: dict[str, Any] = {"enabled": True, "edge": EDGE, "noteEdge": NOTE_EDGE, "tracking": TRACKING, "pages": pages, "logo": None}
    if panel.get("tag"):
        tag = panel["tag"]
        parts = {ink: {"text": paint({}, ink), "key": paint({"key": True}, ink)} for ink in INKS}
        said = [{"text": p["text"], "from": _frame(p["t0"], fps), "to": _frame(p["t1"], fps)} for p in _tag_parts(plan)]
        out = {**out, "tag": {"x": _right_edge(plan), "y": float(tag["y"]), "size": float(tag["size"]), "parts": said, "paint": parts}}
    if logos and panel.get("logo"):
        out = {**out, "logo": {**logos, **dict(zip("xywh", panel["logo"]["box"]))}}
    return out


def _tag_texts(panel: dict[str, Any]) -> list[str]:
    """Everything the offer says, also in a plan that is not right yet."""
    tag = panel.get("tag")
    entries = (tag.get("parts") or [tag]) if isinstance(tag, dict) else []
    return [str(e.get("text", "")) for e in entries if isinstance(e, dict)]


def panel_texts(plan: dict[str, Any]) -> list[tuple[str, str]]:
    """Every word on the pages, for the banned-words scan."""
    panel = plan.get("headline_panel") or {}
    out = [("headline_panel.tag", _plain(text)) for text in _tag_texts(panel)]
    for i, page in enumerate(panel.get("pages") or []):
        if isinstance(page, dict):
            joined = " ".join(str(w.get("text", "")) for w in _timed(page) if isinstance(w, dict))
            out.append((f"headline_panel.pages[{i}]", f"{joined} {(page.get('swap') or {}).get('to', '')} {page.get('note', '')}".strip()))
    return out


# ---------- checks before the render ----------

def _timed(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything on the page that comes up at its own moment."""
    return [*(page.get("items") or []), *(page.get("words") or [])]


def _numbers(value: Any, count: int) -> list[float] | None:
    try:
        found = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    return found if len(found) == count else None


def _setting_errors(cfg: dict[str, Any], given: dict[str, Any], name: str = "headline_panel") -> list[str]:
    errors = [f"{name}.look must be 'plain': the words stand on the picture as it was filmed."] if cfg.get("look", "plain") != "plain" else []
    for key in ("text_box", "box", "words_box", "face_box"):
        box = given.get(key)
        if box is not None and ((n := _numbers(box, 4)) is None or not (n[0] < n[2] and n[1] < n[3])):
            errors.append(f"{name}.{key} must be [left, top, right, bottom] in pixels.")
    for key, allowed in (("align", ALIGNS), ("valign", VALIGNS), ("ink", INK_CHOICES)):
        if given.get(key) is not None and given[key] not in allowed:
            errors.append(f"{name}.{key} must be one of {list(allowed)}.")
    for key in ("max_size", "min_size"):
        if given.get(key) is not None and not SIZES[0] <= float(given[key]) <= SIZES[1]:
            errors.append(f"{name}.{key} must be within [{SIZES[0]:.0f}..{SIZES[1]:.0f}].")
    return errors


def _page_errors(page: Any, i: int, prev_end: float, total_s: float) -> list[str]:
    name = f"headline_panel.pages[{i}]"
    if not isinstance(page, dict) or page.get("kind") not in PAGE_KINDS:
        return [f"{name}.kind must be one of {list(PAGE_KINDS)}."]
    t0, t1 = float(page.get("t0", -1)), float(page.get("t1", -1))
    errors = _setting_errors({}, page, name)
    if t0 < 0 or t1 <= t0 or t1 > total_s + 0.06:
        errors.append(f"{name} invalid timing t0={t0}, t1={t1} (total {total_s}s).")
    if t0 < prev_end - 0.02:
        errors.append(f"{name} starts at {t0} before the page before it ends ({prev_end}).")
    timed, needed = _timed(page), "items" if page["kind"] == "stack" else "words"
    if not page.get(needed) or not all(isinstance(w, dict) and str(w.get("text", "")).strip() and "t" in w for w in timed):
        return [*errors, f"{name} needs {needed}, each with 't' and 'text'."]
    if page["kind"] == "stack" and page.get("words") and page.get("words_box") is None:
        errors.append(f"{name} needs a words_box for the sentence beside its stack.")
    if page.get("columns", 1) not in STACK_COLUMNS or ("columns" in page and page["kind"] != "stack"):
        errors.append(f"{name}.columns must be one of {list(STACK_COLUMNS)}, and only a stack has them.")
    if any(not (t0 - 0.05 <= float(w["t"]) <= t1 + 0.01) for w in timed):
        errors.append(f"{name} has a word timed outside the page.")
    sizes = f"with a size within [{NOTE_SIZES[0]:.0f}..{NOTE_SIZES[1]:.0f}]"
    if page.get("note_at") is not None and ((n := _numbers(page["note_at"], 3)) is None or not page.get("note") or not NOTE_SIZES[0] <= n[2] <= NOTE_SIZES[1]):
        errors.append(f"{name}.note_at must be [x, line, size] for a note, {sizes}.")
    above = page.get("note_above")
    if above is not None and (page.get("note_at") is not None or not page.get("note") or (n := _numbers([above], 1)) is None or not NOTE_SIZES[0] <= n[0] <= NOTE_SIZES[1]):
        errors.append(f"{name}.note_above must be the size of a note right above the words, {sizes}, and goes without note_at.")
    if any(w.get("tone") is not None and w["tone"] not in TONES for w in timed):
        errors.append(f"{name}: a word's tone must be one of {list(TONES)}.")
    ticks = [(float(w["t"]), float(w["tick_t"])) for w in timed if w.get("tick_t") is not None]
    if ticks and page["kind"] != "stack":
        errors.append(f"{name}: only the words of a stack can be ticked.")
    if any(tick < at or tick + 0.2 > t1 + 0.01 for at, tick in ticks):
        errors.append(f"{name}: a tick comes after its word and stands at least 0.2s before the page ends.")
    return errors + word_swap.errors(page, name, t0, t1)


def _logo_errors(plan: dict[str, Any]) -> list[str]:
    logo = plan["headline_panel"].get("logo")
    if logo is None:
        return []
    box = _numbers(logo.get("box"), 4) if isinstance(logo, dict) else None
    if box is None or not str(logo.get("path") or "").strip() or not str(logo.get("dark_path") or "").strip():
        return ["headline_panel.logo needs path (for a dark picture), dark_path (for a light wall) and a box [x, y, width, height]."]
    if box[2] <= 0 or box[3] <= 0 or box[0] < 0 or box[0] + box[2] > int(plan.get("width", 1080)):
        return ["headline_panel.logo needs a box with a size that does not run off the screen."]
    return []


def _tag_errors(plan: dict[str, Any]) -> list[str]:
    tag = plan["headline_panel"].get("tag")
    if tag is None:
        return []
    try:
        size, _, parts = float(tag["size"]), float(tag["y"]), _tag_parts(plan)
    except (KeyError, TypeError, ValueError):
        return ["headline_panel.tag needs text (or parts, each with text, t0 and t1), size and y (the line its letters stand on)."]
    if not all(_plain(p["text"]) for p in parts):
        return ["headline_panel.tag.text must not be empty."]
    if any(p["t1"] <= p["t0"] for p in parts) or any(b["t0"] < a["t1"] - 0.01 for a, b in zip(parts, parts[1:])):
        return ["headline_panel.tag.parts must follow each other, each from t0 to a later t1."]
    if not TAG_SIZES[0] <= size <= TAG_SIZES[1]:
        return [f"headline_panel.tag.size must be within [{TAG_SIZES[0]:.0f}..{TAG_SIZES[1]:.0f}]."]
    logo = plan["headline_panel"].get("logo")
    free = float(logo["box"][0]) + float(logo["box"][2]) + TAG_GAP if logo else float(settings(plan)["text_box"][0])
    start = min(tag_box(plan, p)["x0"] for p in parts)
    return [] if start >= free else [f"headline_panel.tag is too wide: it starts at x {start:.0f}, its room at {free:.0f}."]


def _during(part: dict[str, Any], page: dict[str, Any] | None) -> bool:
    return page is None or (part["t0"] < float(page["t1"]) - 0.02 and part["t1"] > float(page["t0"]) + 0.02)


def fixed_boxes(plan: dict[str, Any], page: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The logo and the line beside it: everything it ever says, or only what it says during one page."""
    panel = plan["headline_panel"]
    out = []
    if panel.get("logo"):
        x, y, w, h = (float(v) for v in panel["logo"]["box"])
        out.append({"page": "all", "text": "logo", "edge": 0.0, "x0": x, "y0": y, "x1": x + w, "y1": y + h})
    return [*out, *({"page": "all", "text": "tag", "edge": 0.0, **tag_box(plan, p)} for p in _tag_parts(plan) if _during(p, page))]


def _meet(a: dict[str, Any], b: dict[str, Any], gap: float) -> bool:
    return a["x0"] < b["x1"] + gap and b["x0"] < a["x1"] + gap and a["y0"] < b["y1"] + gap and b["y0"] < a["y1"] + gap


class Stretch(NamedTuple):
    """Frames in which one page (None: only the logo and its line) stands on one shot."""

    page: int | None
    shot: int
    first: int
    last: int

    def moments(self) -> list[int]:
        return sorted({self.first, (self.first + self.last) // 2, self.last})


def stretches(plan: dict[str, Any]) -> list[Stretch]:
    """Everything that is written over the footage, shot by shot, up to the end card."""
    fps, shots, pages = int(plan.get("fps", 30)), plan["shots"], plan["headline_panel"]["pages"]
    card = end_card.card_of(plan) if end_card.is_full_card(plan) else None
    over = screen_place.frame_at(card["start_s"], fps) if card else int(ALL_THE_TIME * fps)
    ends = [*(screen_place.frame_at(s["t0"], fps) for s in shots[1:]), max(over, screen_place.frame_at(shots[-1]["t1"], fps))]
    row = bool(fixed_boxes(plan))
    found: list[Stretch] = []
    for n, (shot, end) in enumerate(zip(shots, ends)):
        start, stop = screen_place.frame_at(shot["t0"], fps), min(end, over, screen_place.frame_at(shots[-1]["t1"], fps))
        times = [(i, max(start, screen_place.frame_at(p["t0"], fps)), min(stop, screen_place.frame_at(p["t1"], fps)) - 1) for i, p in enumerate(pages)]
        spans = [*times, *([(None, start, stop - 1)] if row and shot.get("logoInk") != "none" else [])]
        found += [Stretch(page, n, first, last) for page, first, last in spans if first <= last]
    return found


def faces_in(plan: dict[str, Any], index: int) -> list[list[float]] | None:
    """The faces in the footage of a shot, as boxes. Empty: nobody is there. None: nobody says."""
    shots = plan["shots"]
    shot, said = shots[index], shots[index].get("faceBox")
    if shot.get("facesSeen") is not None:  # looked up in the picture itself, each with its frame: see faces.py
        return [list(map(float, box)) for _, *box in shot["facesSeen"]]
    if said is not None:
        return [] if said == NOBODY else [list(map(float, said))]
    if shot["kind"] == "broll_full":
        return None
    usual = settings(plan)["face_box"]
    if usual:
        return [list(map(float, usual))]
    before = [n for n in range(index) if shots[n]["kind"] != "broll_full"]
    return faces_in(plan, before[-1]) if shot["kind"] == "end_hold" and before else None  # his last picture stands still there


def _faces_on_screen(plan: dict[str, Any], stretch: Stretch) -> list[dict[str, float]]:
    """The faces of a shot where the viewer sees them: at the start, in the middle and at the end of a stretch."""
    fps, size, shot = int(plan.get("fps", 30)), (int(plan.get("width", 1080)), int(plan.get("height", 1920))), plan["shots"][stretch.shot]
    if shot.get("facesSeen") is not None:
        found = [(int(frame), box) for frame, *box in shot["facesSeen"] if stretch.first <= frame <= stretch.last]
    else:
        found = [(frame, box) for frame in stretch.moments() for box in faces_in(plan, stretch.shot) or []]
    placed = [(screen_place.place_of(shot, frame, fps, size), box) for frame, box in found]
    return [{"x0": p.left + x0 * p.scale, "y0": p.top + y0 * p.scale, "x1": p.left + x1 * p.scale, "y1": p.top + y1 * p.scale}
            for p, (x0, y0, x1, y1) in placed]


def unseen_scenes(plan: dict[str, Any]) -> list[int]:
    """Scenes under words for which nobody says whether a face is there. faces.py can look."""
    return sorted({s.shot for s in stretches(plan) if plan["shots"][s.shot]["kind"] == "broll_full" and faces_in(plan, s.shot) is None})


def face_errors(plan: dict[str, Any]) -> list[str]:
    """Words, the logo or its line on a face, and pictures of him under words without a note where his face is."""
    boxes, fps, errors = text_boxes(plan), int(plan.get("fps", 30)), []
    blind = sorted({s.shot for s in stretches(plan) if plan["shots"][s.shot]["kind"] != "broll_full" and faces_in(plan, s.shot) is None})
    if blind:
        errors.append(f"headline_panel.face_box is missing: words stand over his picture (shots {', '.join(map(str, blind))}) and nobody says where his face is, "
                      "so nobody can keep them off it. Give [left, top, right, bottom] in pixels of the footage, or a faceBox in each of these shots.")
    covered: dict[int, set[str]] = {}
    for stretch in stretches(plan):
        faces = _faces_on_screen(plan, stretch)
        if stretch.page is None:
            row = fixed_boxes(plan, {"t0": stretch.first / fps, "t1": (stretch.last + 1) / fps})
            over = {b["text"] for b in row if any(_meet(b, face, 0) for face in faces)}
            if "logo" in over:
                errors.append(f"shots[{stretch.shot}]: the logo stands on a face. Take another stretch of the clip or end the scene earlier; only if that does not help let the logo go for this scene: "
                              "\"logoInk\": \"none\" (hide_row in a short plan).")
            elif over:
                errors.append(f"shots[{stretch.shot}]: the line beside the logo stands on a face. Let the line pause here (t1 of one part, t0 of the next; `to` and `from` in a short plan). The logo stays.")
            continue
        over = {b["text"] for b in boxes if b["page"] == stretch.page and any(_meet(b, face, 0) for face in faces)}
        covered = {**covered, stretch.page: covered.get(stretch.page, set()) | over}
    return [*errors, *(f"headline_panel.pages[{i}] writes over his face: {', '.join(sorted(over))}." for i, over in sorted(covered.items()) if over)]


def not_looked_at(plan: dict[str, Any]) -> list[str]:
    """Scenes under words of which nobody knows whether a face is in them. The final check does not pass with one of these."""
    return [f"shots[{n}] (clip {plan['shots'][n].get('clip')!r}) has words over it, and nobody has looked whether a face is under them." for n in unseen_scenes(plan)]


def _row_is_shown(plan: dict[str, Any], page: dict[str, Any]) -> bool:
    """Whether the logo and the offer are on the picture at any moment of this page."""
    during = [s for s in plan["shots"] if float(s["t0"]) < float(page["t1"]) - 0.02 and float(s["t1"]) > float(page["t0"]) + 0.02]
    return any(s.get("logoInk") != "none" for s in during)


def _layout_errors(plan: dict[str, Any]) -> list[str]:
    cfg, pages, errors = settings(plan), plan["headline_panel"]["pages"], []
    for i, page in enumerate(layout_pages(plan)):
        size, least = min(w["size"] for w in _timed(page)), float(pages[i].get("min_size", cfg["min_size"]))
        if size < least:
            errors.append(f"headline_panel.pages[{i}] is too long for its box: type would shrink to {size:.0f}px (least {least:.0f}). "
                          "Split it into two pages or give it more room.")
    boxes = text_boxes(plan)
    fixed = [fixed_boxes(plan, page) if _row_is_shown(plan, page) else [] for page in pages]
    for box in boxes:
        for other in fixed[box["page"]]:
            if _meet(box, other, GAP):
                errors.append(f"headline_panel.pages[{box['page']}] ({box['text']!r}) is too close to the {other['text']}.")
    for i, page in enumerate(pages):
        beside = {str(w["text"]) for w in page.get("words", [])} if page["kind"] == "stack" else set()
        listed, said = ([b for b in boxes if b["page"] == i and (b["text"] in beside) is side] for side in (False, True))
        if any(_meet(a, b, 0) for a in listed for b in said):
            errors.append(f"headline_panel.pages[{i}]: the sentence in words_box runs into the stack.")
    return errors + face_errors(plan) + card_errors(plan)


def _shot_frames(plan: dict[str, Any], n: int, fps: int) -> tuple[int, int]:
    shots = plan["shots"]
    end = shots[n + 1]["t0"] if n + 1 < len(shots) else shots[n]["t1"]
    return screen_place.frame_at(shots[n]["t0"], fps), screen_place.frame_at(end, fps) - 1


def _card_faces(plan: dict[str, Any], n: int, first: int, last: int) -> list[dict[str, float]]:
    """The faces on screen in shot n while a card stands there. Faces seen only outside the card's frames still count."""
    seen = _faces_on_screen(plan, Stretch(None, n, first, last))
    if seen or plan["shots"][n].get("facesSeen") is None:
        return seen
    a, b = _shot_frames(plan, n, int(plan.get("fps", 30)))
    return _faces_on_screen(plan, Stretch(None, n, a, b))


def _safe_edges(plan: dict[str, Any]) -> dict[str, float] | None:
    sa = (plan.get("qa") or {}).get("safe_area")
    if not (isinstance(sa, dict) and sa.get("enabled", False)):
        return None
    w, h = float(plan.get("width", 1080)), float(plan.get("height", 1920))
    return {"x0": float(sa.get("left_px", 40)), "x1": w - float(sa.get("right_px", 130)), "y0": float(sa.get("top_px", 220)), "y1": h - float(sa.get("bottom_px", 380))}


def _place_errors(i: int, box: dict[str, float], plan: dict[str, Any]) -> list[str]:
    safe = _safe_edges(plan)
    if not safe:
        return []
    out = box["x0"] < safe["x0"] - 1 or box["x1"] > safe["x1"] + 1 or box["y0"] + fact_card_box.RISE < safe["y0"] - 1 or box["y1"] > safe["y1"] + 1
    return [f"fact_cards[{i}] sits at x {box['x0']:.0f}-{box['x1']:.0f}, y {box['y0'] + fact_card_box.RISE:.0f}-{box['y1']:.0f}, outside the safe area "
            f"x {safe['x0']:.0f}-{safe['x1']:.0f}, y {safe['y0']:.0f}-{safe['y1']:.0f}."] if out else []


def _one_card_errors(plan: dict[str, Any], i: int, card: dict[str, Any], boxes: list[dict[str, Any]]) -> list[str]:
    fps, pages, errors = int(plan.get("fps", 30)), plan["headline_panel"]["pages"], []
    wide = [f"{field} {w:.0f} px" for field, w in fact_card_box.line_widths(card) if w > fact_card_box.INNER]
    if wide:
        errors.append(f"fact_cards[{i}] has a line wider than the card ({', '.join(wide)}; most {fact_card_box.INNER:.0f}): shorten it or move words to another line.")
    if float(card["t1"]) - float(card["t0"]) < fact_card_box.MIN_SECONDS - 1e-6:
        errors.append(f"fact_cards[{i}] stands {float(card['t1']) - float(card['t0']):.2f}s, too short to read once (least {fact_card_box.MIN_SECONDS}s).")
    box, first, last = fact_card_box.card_box(card, float(plan.get("width", 1080))), screen_place.frame_at(card["t0"], fps), screen_place.frame_at(card["t1"], fps) - 1
    errors += _place_errors(i, box, plan)
    for p, page in enumerate(pages):
        if screen_place.frame_at(page["t0"], fps) <= last and screen_place.frame_at(page["t1"], fps) - 1 >= first \
                and any(_meet(b, box, GAP) for b in boxes if b["page"] == p):
            errors.append(f"fact_cards[{i}] stands on the words of headline_panel.pages[{p}]: move the card or give the page a box clear of it.")
    shown = [s for s in plan["shots"] if s.get("logoInk") != "none" and s["t0"] < card["t1"] and s["t1"] > card["t0"]]
    if shown and any(_meet(b, box, GAP) for b in fixed_boxes(plan, {"t0": card["t0"], "t1": card["t1"]})):
        errors.append(f"fact_cards[{i}] stands on the logo or the line beside it: move the card.")
    for n in range(len(plan["shots"])):
        a, b = _shot_frames(plan, n, fps)
        a, b = max(a, first), min(b, last)
        if a > b:
            continue
        if faces_in(plan, n) is None:
            errors.append(f"fact_cards[{i}] stands over shots[{n}] and nobody says where a face is: give headline_panel.face_box, a faceBox, or \"{NOBODY}\".")
        elif any(_meet(box, face, 0) for face in _card_faces(plan, n, a, b)):
            errors.append(f"fact_cards[{i}] stands on a face in shots[{n}]: move the card or let it go earlier.")
    cta = plan.get("end_cta") if isinstance(plan.get("end_cta"), dict) else {}
    if cta.get("enabled", False) and cta.get("start_s") is not None and float(card["t1"]) > float(cta["start_s"]) + 0.02:
        errors.append(f"fact_cards[{i}] still stands when the last card comes ({float(cta['start_s']):.2f}s): let it go before.")
    return errors


def card_errors(plan: dict[str, Any]) -> list[str]:
    """Fact cards beside the words: at every moment one stands it keeps off the words and the faces, and it is gone before the last card."""
    cards = [c for c in plan.get("fact_cards") or [] if isinstance(c, dict) and _numbers([c.get("t0"), c.get("t1")], 2)]
    if not cards:
        return []
    boxes = text_boxes(plan)
    return [e for i, card in enumerate(cards) for e in _one_card_errors(plan, i, card, boxes)]


def validate_panel(plan: dict[str, Any], total_s: float) -> list[str]:
    """Plain-language problems with the panel, empty when it is fine."""
    if not is_enabled(plan):
        return []
    panel = plan["headline_panel"]
    pages = panel.get("pages")
    if not isinstance(pages, list) or not pages:
        return ["headline_panel.pages must be a non-empty list."]
    errors = _setting_errors(settings(plan), panel)
    unknown = sorted(set(panel) - KNOWN)
    if unknown:
        errors.append(f"headline_panel: {', '.join(unknown)} is not a setting (known: {', '.join(sorted(KNOWN))}).")
    for other in ("memory_points", "brand_logo"):
        if isinstance(plan.get(other), dict) and plan[other].get("enabled", False):
            errors.append(f"headline_panel and {other} would sit on top of each other: switch {other} off.")
    if plan.get("captions"):
        errors.append("headline_panel already shows his words: leave captions empty.")
    shots = plan.get("shots") if isinstance(plan.get("shots"), list) else []
    if not shots or not all(isinstance(s, dict) and _numbers([s.get("t0"), s.get("t1")], 2) for s in shots):
        return [*errors, "headline_panel needs shots, each with t0 and t1: without them nobody knows what stands under the words."]
    odd = sorted({str(s.get("kind")) for s in shots} - set(SHOT_KINDS))
    if odd:
        return [*errors, f"headline_panel supports the shots {list(SHOT_KINDS)} only (found {odd})."]
    for i, shot in enumerate(shots):
        said = shot.get("faceBox")
        if said is not None and said != NOBODY and ((n := _numbers(said, 4)) is None or isinstance(said, str) or not (n[0] < n[2] and n[1] < n[3])):
            errors.append(f"shots[{i}].faceBox must be [left, top, right, bottom] in pixels of the footage, or \"{NOBODY}\" when no face is in this scene.")
    errors += screen_place.errors(shots, (int(plan.get("width", 1080)), int(plan.get("height", 1920))))
    errors += [f"shots[{i}].logoInk must be one of {list(LOGO_INKS)}." for i, s in enumerate(shots)
               if s.get("logoInk") is not None and s["logoInk"] not in LOGO_INKS]
    errors += _logo_errors(plan) or _tag_errors(plan)  # the line's room is measured from the logo
    prev_end = 0.0
    for i, page in enumerate(pages):
        errors.extend(_page_errors(page, i, prev_end, total_s))
        prev_end = float(page.get("t1", prev_end)) if isinstance(page, dict) else prev_end
    return errors or _layout_errors(plan)


# ---------- on the tightened timeline ----------

def remap_panel(panel: dict[str, Any], rmap: Callable[[float], float], shots: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The same panel with every time moved onto the tightened timeline. shots: as planned, before that move."""
    move = word_swap.clock_for(rmap, shots or [])

    def shift(entry: dict[str, Any]) -> dict[str, Any]:
        return {**entry, "t": rmap(float(entry["t"])), **({"tick_t": move(float(entry["tick_t"]))} if entry.get("tick_t") is not None else {})}

    pages = []
    for page in panel.get("pages") or []:
        t0, t1 = rmap(float(page["t0"])), rmap(float(page["t1"]))
        timed = {key: [shift(e) for e in page[key]] for key in ("words", "items") if page.get(key)}
        moved = {**page, "t0": t0, "t1": t1, **timed}
        pages.append({**moved, **word_swap.remap({**page, **timed}, t0, t1, move)})
    tag = panel.get("tag")
    parts = [{**p, "t0": rmap(float(p["t0"])), "t1": rmap(float(p["t1"]))} for p in tag["parts"]] if isinstance(tag, dict) and tag.get("parts") else None
    return {**panel, "pages": pages, **({"tag": {**tag, "parts": parts}} if parts else {})}


# ---------- checks on the finished video ----------

def safe_area_violations(plan: dict[str, Any], safe: dict[str, int]) -> tuple[list[str], dict[str, float]]:
    """Words outside the safe box, and the outer edges of everything the panel draws, outlines included."""
    boxes = [{**b, "x0": b["x0"] - b["edge"], "y0": b["y0"] - b["edge"], "x1": b["x1"] + b["edge"], "y1": b["y1"] + b["edge"]}
             for b in [*text_boxes(plan), *fixed_boxes(plan)]]
    slack = 8  # an outline may stand out this far; the letters themselves may not
    found = [f"headline_panel page {b['page']} ({b['text']!r}) sits at x {b['x0']:.0f}-{b['x1']:.0f}, "
             f"y {b['y0']:.0f}-{b['y1']:.0f}, outside x {safe['x0']}-{safe['x1']}, y {safe['y0']}-{safe['y1']}"
             for b in boxes
             if b["x0"] + min(b["edge"], slack) < safe["x0"] - 1 or b["x1"] - min(b["edge"], slack) > safe["x1"] + 1
             or b["y0"] + min(b["edge"], slack) < safe["y0"] - 1 or b["y1"] - min(b["edge"], slack) > safe["y1"] + 1]
    edges = {"x0": min(b["x0"] for b in boxes), "y0": min(b["y0"] for b in boxes),
             "x1": max(b["x1"] for b in boxes), "y1": max(b["y1"] for b in boxes)}
    return found, {k: round(v, 1) for k, v in edges.items()}


def _drawn_share(patch: np.ndarray, colour: np.ndarray) -> float:
    """How far the strongest strokes have come from the ground behind the word (0) to the colour asked for (1)."""
    flat = patch.reshape(-1, 3).astype(np.float32)
    ground = np.median(flat, 0)
    way = colour - ground
    length = float(way @ way)
    if length < 900:  # the ground already has nearly the colour of the word: count the pixels that hit it
        near = np.sqrt(((flat - colour) ** 2).sum(1)) < 40
        return 1.0 if near.mean() > 0.2 else 0.0
    share = (flat - ground) @ way / length
    k = min(20, share.size)
    return float(np.partition(share, -k)[-k:].mean())


def _read_frame(mp4: Path, second: float, width: int, height: int) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{second:.4f}", "-i", str(mp4), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, stdin=subprocess.DEVNULL, check=True).stdout
    if len(raw) != width * height * 3:
        raise RuntimeError(f"No frame at {second:.3f}s in {mp4.name}")
    return np.frombuffer(raw, np.uint8).reshape(height, width, 3)


def _rgb(hex_colour: str | None) -> np.ndarray:
    return np.array([int(str(hex_colour)[i:i + 2], 16) for i in (1, 3, 5)], np.float32)


def measure_words(mp4: Path, plan: dict[str, Any], least: float = 0.85) -> dict[str, Any]:
    """Look at the finished video at the end of every page: each word must be there, in its colour, where it was placed."""
    fps, width, height = int(plan.get("fps", 30)), int(plan.get("width", 1080)), int(plan.get("height", 1920))
    pages = layout_pages(plan)
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = list(pool.map(lambda p: _read_frame(mp4, p["t1"] - 2.0 / fps, width, height), pages))
    weak: list[str] = []
    checked = 0

    def look(page: int, name: str, box: dict[str, Any], colour: str | None, want: float) -> None:
        nonlocal checked, weak
        y0, y1, x0, x1 = (max(0, int(v)) for v in (box["y0"], box["y1"] + 1, box["x0"], box["x1"] + 1))
        got = _drawn_share(frames[page][y0:y1, x0:x1], _rgb(colour))
        checked += 1
        weak = [*weak, f"page {page} ({name!r}) reads {got:.2f}, needs {want:.2f}"] if got < want else weak

    for b in text_boxes(plan):
        if not b.get("gone"):
            look(b["page"], b["text"], b, b.get("color") or paint(b, pages[b["page"]]["ink"])["fill"], 0.6 if b.get("note") else least)
    for part in _tag_parts(plan):
        seen = [i for i, p in enumerate(pages) if part["t0"] <= p["t1"] - 2.0 / fps < part["t1"]]
        shots = {i: screen_place.shot_at(plan["shots"], screen_place.frame_at(pages[i]["t1"], fps) - 2, fps) for i in seen}
        shown = [i for i in seen if shots[i].get("logoInk") != "none"]
        for i in sorted({shown[0], shown[len(shown) // 2]} if shown else set()):
            look(i, f"the line beside the logo: {_plain(part['text'])}", tag_box(plan, part), paint({}, str(shots[i].get("logoInk", "light")))["fill"], least)
    return {"checked": checked, "weak": weak, "passed": not weak}
