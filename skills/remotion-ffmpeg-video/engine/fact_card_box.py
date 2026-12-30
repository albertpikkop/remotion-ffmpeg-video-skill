"""Where a fact card stands on the picture, measured the way template/src/Reel.tsx (renderFactCard) draws it.

The card is centred, one line each for kicker, headline and sub, never wrapped (white-space: nowrap), at most 940 px wide.
"""
from __future__ import annotations

from typing import Any

from word_layout import FONT_DIR, MEASURE_PX, font_at_measure

MAX_WIDTH = 940.0
PAD_X, PAD_TOP, PAD_BOTTOM, BORDER = 34.0, 15.0, 17.0, 2.0
INNER = MAX_WIDTH - 2 * (PAD_X + BORDER)
NORMAL_LINE = 1.21  # CSS line-height "normal" for Inter
HIGHLIGHT_PAD = 28.0  # the highlighted run has 14 px of padding on each side
RISE = 14.0  # the card comes in from 14 px above its top (translateY in Reel.tsx)
MIN_SECONDS = 2.5  # a card must stand long enough to be read once slowly
LINES = (  # field, font, size px, line height, letter spacing px, space above, upper case
    ("kicker", "Inter-ExtraBold.ttf", 27.0, NORMAL_LINE, 2.2, 0.0, True),
    ("headline", "Inter-Black.ttf", 48.0, 1.14, 0.0, 5.0, False),
    ("sub", "Inter-Bold.ttf", 32.0, 1.15, 0.0, 5.0, False),
)


def _width(text: str, font: str, size: float, spacing: float, upper: bool, marked: int) -> float:
    shown = text.upper() if upper else text
    return font_at_measure(FONT_DIR / font).getlength(shown) / MEASURE_PX * size + spacing * len(shown) + HIGHLIGHT_PAD * marked


def line_widths(card: dict[str, Any]) -> list[tuple[str, float]]:
    """Each line the card shows, with its width in px."""
    out = []
    for field, font, size, _, spacing, _, upper in LINES:
        text = str(card.get(field) or "")
        if text.strip():
            marked = (text.count("==") // 2 + sum(text.lower().count(str(h).lower()) for h in card.get("highlights") or [] if str(h))) if field == "headline" else 0
            out.append((field, _width(text.replace("==", ""), font, size, spacing, upper, marked)))
    return out


def card_box(card: dict[str, Any], frame_width: float = 1080.0) -> dict[str, float]:
    """x0, y0, x1, y1 of the card in screen pixels."""
    widths = line_widths(card)
    first = True
    height = 2 * BORDER + PAD_TOP + PAD_BOTTOM
    for field, _, size, line, _, above, _ in LINES:
        if str(card.get(field) or "").strip():
            height += size * line + (0.0 if first else above)
            first = False
    width = min(MAX_WIDTH, max((w for _, w in widths), default=0.0) + 2 * (PAD_X + BORDER))
    top = float(card.get("top", 282))
    left = (frame_width - width) / 2.0
    return {"x0": left, "y0": top - RISE, "x1": left + width, "y1": top + height}
