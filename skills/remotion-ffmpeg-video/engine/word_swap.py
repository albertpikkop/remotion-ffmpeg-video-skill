"""The last word of a page gives way to another one, and his hand is what does it.

Two ways, "how" in the plan:
"shot" (a slingshot): he shoots the old word off the wall and shoots the new one into its place, letter by letter, from his hand.
"knock": his hand sweeps through the old word and takes it along, and the new one drops into its place.
The template is told every moment in frames and has no timing of its own, apart from how the move looks.
"""
from __future__ import annotations

from typing import Any, Callable

import screen_place
from word_layout import text_width

HOWS = ("shot", "knock")
MOMENTS = {"shot": ("out_t", "load_t", "in_t"), "knock": ("hit_t", "land_t")}
OTHER_TONE = {"good": "bad", "bad": "good"}  # a good word takes the place of a bad one, or the other way round
HIT = 3  # frames from his hand to the old word
FLY = 6  # one letter's way from his hand to the wall
STEP = 1  # the next letter leaves this much later
STAND_S = 0.4  # the new word has to stand at least this long before the page ends
FOOTAGE = (1080, 1920)


def _how(swap: dict[str, Any]) -> str:
    return str(swap.get("how", "shot"))


def errors(page: dict[str, Any], name: str, t0: float, t1: float) -> list[str]:
    swap = page.get("swap")
    if swap is None:
        return []
    if page["kind"] != "phrase":
        return [f"{name}.swap needs a phrase page: its last word is the one that gives way."]
    if _how(swap) not in HOWS or swap.get("tone", "good") not in OTHER_TONE:
        return [f"{name}.swap: how must be one of {list(HOWS)}, and tone (of the new word) one of {list(OTHER_TONE)}."]
    moments, to = MOMENTS[_how(swap)], str(swap.get("to", "")).strip()
    try:
        times = [float(swap[k]) for k in moments]
        found = _knock_errors(swap, name) if _how(swap) == "knock" else _shot_errors(swap, name)
    except (KeyError, TypeError, ValueError):
        needs = "push ([right, down] in pixels)" if _how(swap) == "knock" else "hand (a list of [t, x, y] in pixels of the footage)"
        return [f"{name}.swap needs to, {', '.join(moments)} and {needs}."]
    if len(to.split()) != 1:
        found.append(f"{name}.swap.to must be one word.")
    if times[0] < t0 or any(b <= a for a, b in zip(times, times[1:])):
        found.append(f"{name}.swap: {' and '.join(moments)} must follow each other inside the page.")
    stands = times[-1] + (((max(len(to), 1) - 1) * STEP + FLY) / 30 if _how(swap) == "shot" else 0.0)
    if stands + STAND_S > t1 + 0.01:
        found.append(f"{name}.swap: the new word stands only from {stands:.2f}s, the page ends at {t1:.2f}s (least {STAND_S}s).")
    return found


def _shot_errors(swap: dict[str, Any], name: str) -> list[str]:
    hand = [(float(t), float(x), float(y)) for t, x, y in swap["hand"]]
    found = []
    if not hand or any(b[0] <= a[0] for a, b in zip(hand, hand[1:])):
        found.append(f"{name}.swap.hand needs at least one [t, x, y], each later than the one before.")
    if any(not (0 <= x <= FOOTAGE[0] and 0 <= y <= FOOTAGE[1]) for _, x, y in hand):
        found.append(f"{name}.swap.hand lies outside the footage ({FOOTAGE[0]} x {FOOTAGE[1]}).")
    return found


def _knock_errors(swap: dict[str, Any], name: str) -> list[str]:
    right, down = (float(v) for v in swap["push"])
    return [] if abs(right) + abs(down) >= 100 else [f"{name}.swap.push must take the word at least 100 pixels away, the way his hand goes."]


def clock_for(rmap: Callable[[float], float], shots: list[dict[str, Any]]) -> Callable[[float], float]:
    """The swap follows his hands. Over a scene it runs on the clip's own clock, which no shorter pause can move."""
    def move(t: float) -> float:
        scene = next((s for s in shots if s.get("kind") == "broll_full" and float(s["t0"]) <= t < float(s["t1"])), None)
        return round(rmap(float(scene["t0"])) + t - float(scene["t0"]), 4) if scene else rmap(t)

    return move


def remap(page: dict[str, Any], t0: float, t1: float, move: Callable[[float], float]) -> dict[str, Any]:
    """The swap on the tightened timeline. Refused when the new word would not stand long enough any more."""
    if not page.get("swap"):
        return {}
    swap = page["swap"]
    moved = {**swap, **{k: move(float(swap[k])) for k in MOMENTS[_how(swap)]},
             **({"hand": [[move(float(t)), x, y] for t, x, y in swap["hand"]]} if swap.get("hand") else {})}
    wrong = errors({**page, "swap": moved}, "after the pauses were shortened: page", t0, t1)
    if wrong:
        raise ValueError(" ".join(wrong))
    return {"swap": moved}


def longest_last_word(page: dict[str, Any]) -> list[dict[str, Any]]:
    """The words to measure a page with: for a swap the longer of the two, so nothing moves when they change places."""
    words, swap = page["words"], page.get("swap")
    if not swap:
        return words
    longer = max(str(words[-1]["text"]), str(swap["to"]), key=text_width)
    return [*words[:-1], {**words[-1], "text": longer}]


def layout(page: dict[str, Any], placed: list[dict[str, Any]]) -> dict[str, Any]:
    """The words of the page, and the new word letter by letter in the place of the old one. placed: from longest_last_word."""
    if not page.get("swap"):
        return {"words": placed}
    tone = str(page["swap"].get("tone", "good"))
    old = {**placed[-1], "text": str(page["words"][-1]["text"]), "tone": OTHER_TONE[tone]}
    text, size = str(page["swap"]["to"]), old["size"]
    letters = [{"text": c, "x": round(old["x"] + (text_width(text[:n + 1]) - text_width(c)) * size, 1)} for n, c in enumerate(text)]
    new = {"text": text, "x": old["x"], "y": old["y"], "size": size, "tone": tone, "letters": letters,
           "width": round(text_width(text) * size, 1), "oldWidth": round(text_width(old["text"]) * size, 1)}
    return {"words": [*placed[:-1], old], "swap": new}


def props(plan: dict[str, Any], placed: dict[str, Any], asked: dict[str, Any], fps: int) -> dict[str, Any]:
    """The moments of the swap in frames; for the slingshot also his hand in screen pixels."""
    swap = asked["swap"]
    frames = [int(round(float(swap[k]) * fps)) for k in MOMENTS[_how(swap)]]
    if _how(swap) == "knock":
        kept = {k: v for k, v in placed["swap"].items() if k != "letters"}
        return {**kept, "how": "knock", "hitFrame": frames[0], "landFrame": frames[1], "push": [float(v) for v in swap["push"]]}
    size, (out_frame, load_frame, in_frame) = (int(plan.get("width", 1080)), int(plan.get("height", 1920))), frames
    letters = [{**letter, "from": in_frame + n * STEP, "to": in_frame + n * STEP + FLY} for n, letter in enumerate(placed["swap"]["letters"])]
    seen: dict[int, list[float]] = {}
    for t, x, y in swap["hand"]:
        frame = int(round(float(t) * fps))
        seen = {**seen, frame: [frame, *screen_place.on_screen(plan["shots"], frame, float(x), float(y), fps, size)]}
    return {**placed["swap"], "how": "shot", "letters": letters, "outFrame": out_frame, "hitFrame": out_frame + HIT, "loadFrame": load_frame,
            "hand": [seen[f] for f in sorted(seen)]}
