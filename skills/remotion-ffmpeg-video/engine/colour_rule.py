"""The colours of a video stay exactly as they were filmed, on the speaker and on every scene.

The engine has no step that could change them any more. This check tells whoever writes a plan, in plain words, that
what the plan asks for is gone. iPhone HDR goes through Apple's own converter (color_convert.py) and nothing else.
"""
from __future__ import annotations

import re
from typing import Any

RULE = "The colours of a video are never changed (standing rule since 24 Dec 2026)."
GRADE_KEYS = ("contrast", "saturation", "gamma")
OLD_LOOKS = ("panel", "room")
OLD_LOOK_SETTINGS = ("room", "solid_until", "fade_until", "edge_shade", "video_shift_y", "dim_opacity")
SCRIMS = {"topScrim": 0.0, "lowerFade": 0.0}
OLD_CAPTION_STYLE = "pill"
# Settings that would change the picture, wherever they stand: the name without _ and capitals, and the value that changes nothing
COLOUR_SETTINGS = {
    **dict.fromkeys(("contrast", "saturation", "gamma"), 1.0),
    **dict.fromkeys(("colorgrade", "colourgrade", "grade", "grading", "lut", "filter", "filters", "brightness", "exposure", "hue", "tint", "warmth",
                     "temperature", "vibrance", "sharpen", "sharpness", "unsharp", "vignette", "scrim", "topscrim", "bottomscrim", "lowerfade", "dim",
                     "dimopacity", "darken"), 0.0),
}
NAMED_ABOVE = re.compile(r"source\.color_grade|shots\[\d+\]\.(topScrim|lowerFade)|pieces\[\d+\]\.unsharp|headline_panel\.dim_opacity")  # these have their own words


def _asks_for(value: Any, neutral: float) -> bool:
    """True when the value would change something. Text and other odd values count as a change: better one question too many."""
    if value is None:
        return False
    try:
        return abs(float(value) - neutral) > 1e-6
    except (TypeError, ValueError):
        return True


def _grade_errors(source: Any) -> list[str]:
    grade = source.get("color_grade") if isinstance(source, dict) else None
    if not grade:
        return []
    if not isinstance(grade, dict):
        return [f"source.color_grade: take it out. {RULE}"]
    errors = [f"source.color_grade.lut: take the colour table out. {RULE}"] if grade.get("lut") else []
    changed = [k for k in GRADE_KEYS if _asks_for(grade.get(k), 1.0)]
    unknown = sorted(set(grade) - {"lut", *GRADE_KEYS})
    if changed or unknown:
        errors.append(f"source.color_grade ({', '.join([*changed, *unknown])}): take it out. {RULE}")
    return errors


def _shot_errors(shots: Any) -> list[str]:
    errors: list[str] = []
    for i, shot in enumerate(shots if isinstance(shots, list) else []):
        for key, neutral in SCRIMS.items():
            if isinstance(shot, dict) and _asks_for(shot.get(key), neutral):
                errors.append(f"shots[{i}].{key}: no dark top or bottom is laid over the picture. {RULE}")
    return errors


def _panel_errors(panel: Any) -> list[str]:
    if not isinstance(panel, dict) or not panel.get("enabled", False):
        return []
    errors: list[str] = []
    if panel.get("look") in OLD_LOOKS:
        errors.append(f"headline_panel.look '{panel['look']}' darkened the wall or the top of the picture and is gone; use 'plain'. {RULE}")
    left = [k for k in OLD_LOOK_SETTINGS if k in panel]
    if left:
        errors.append(f"headline_panel ({', '.join(left)}): these settings belonged to the darkened looks. Take them out. {RULE}")
    return errors


def asks_for_box(plan: dict[str, Any]) -> bool:
    return str(plan.get("caption_style") or "").strip().lower() == OLD_CAPTION_STYLE


def _caption_errors(plan: dict[str, Any]) -> list[str]:
    if not asks_for_box(plan):
        return []
    return [f"caption_style '{OLD_CAPTION_STYLE}' laid a dark box over the picture and is gone; use 'clean_text' or leave it out. {RULE}"]


def _neutral_value(key: Any) -> float | None:
    return COLOUR_SETTINGS.get(re.sub(r"[_-]", "", str(key)).lower())


def _changes_something(value: Any, neutral: float) -> bool:
    if isinstance(value, dict):
        return any(_changes_something(inner, _neutral_value(key) or 0.0) for key, inner in value.items())
    return value not in ("", []) and _asks_for(value, neutral)


def _places(part: Any, at: str = "") -> list[str]:
    """Where in the plan a colour setting stands that would change something, at any depth."""
    if isinstance(part, list):
        return [place for i, one in enumerate(part) for place in _places(one, f"{at}[{i}]")]
    found: list[str] = []
    for key, value in part.items() if isinstance(part, dict) else ():
        name, neutral = f"{at}.{key}" if at else str(key), _neutral_value(key)
        found += _places(value, name) if neutral is None else [name] if _changes_something(value, neutral) else []
    return found


def _elsewhere(plan: dict[str, Any]) -> list[str]:
    return [f"{place}: the engine has no such setting, because it would change the picture. Take it out. {RULE}"
            for place in _places(plan) if not NAMED_ABOVE.fullmatch(place)]


def errors(plan: dict[str, Any]) -> list[str]:
    """Everything in this plan that asks for another colour than the one that was filmed."""
    found = [*_grade_errors(plan.get("source")), *_shot_errors(plan.get("shots")), *_panel_errors(plan.get("headline_panel")),
             *_caption_errors(plan), *_elsewhere(plan)]
    for i, piece in enumerate(plan.get("pieces") or []):
        if isinstance(piece, dict) and piece.get("unsharp"):
            found.append(f"pieces[{i}].unsharp: sharpening changes the picture he filmed. Take it out. {RULE}")
    return found
