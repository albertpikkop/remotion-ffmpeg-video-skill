"""Take the text off a screen that stands behind him, when the phone stood on a stand.

A still camera means the screen is known: one moment of the recording without him shows all of it. Every frame is compared with
that picture. Where a frame still shows the text, the text becomes the plain page around it; where it shows him, nothing is
touched, so there is no soft patch and no edge around his hair, hand or shoulder.

The rest of the picture keeps the numbers it was filmed with: the work is done on the stored planes (yuv420p) and only the
difference is added, so no pixel goes through another colour system and back.
"""
from __future__ import annotations

import subprocess
from collections import deque
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

AROUND = {"left": 50, "up": 235, "right": 50, "down": 55}  # how much of the screen around the text is looked at
SAMPLES = 60  # frames that show how the screen looks while he speaks
SAME = 7.0  # two values this close (of 255) are the same thing on a still screen
SEEN_OFTEN = 0.30  # a value that comes back in this share of the frames is the screen, not him
OFF_BY = 9.0  # mean distance from the known screen up to which a spot is the screen
FITTED_OFF_BY = 12.0  # where he nearly always stands the screen is only known from the picture without him, less exactly
TEXT_STANDS_OUT = 22.0  # how much text differs from the page around it
WHITE = 150.0  # white letters: skin, hair and wool are never this bright in all three colours
LETTER = 100.0  # the middle of a letter differs this much from the page
SPECK = 500  # pixels: smaller spots belong to what surrounds them
SKIN = 40.0  # in skin red stands this far above blue; page, letters and grey wool stay below it
TINT = 12.0  # so much more red against blue than on the bare screen: the smear of a fast hand lies over it
HAND = 400  # pixels: a smaller spot of that colour is not a hand
BY_HAND = 61  # the finer work is done this close (pixels) around a hand
AT_ONCE = 8  # frames worked on side by side; the result is the same as one after the other
CRUMB = 12.0  # a thin line or dot that differs this much from what is around it is left of a letter
# Raw pictures carry no note about their colours. Without this ffmpeg takes them for the old TV standard and shifts every colour
AS_STORED = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
_LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def _cv2():
    try:
        import cv2
    except ImportError as err:  # pragma: no cover - only on a machine without it
        raise RuntimeError("still_screen needs OpenCV (python package opencv-python-headless)") from err
    return cv2


def _soft(a: np.ndarray, sigma: float) -> np.ndarray:
    return _cv2().GaussianBlur(a.astype(np.float32), (0, 0), sigma)


def _box(size: int) -> np.ndarray:
    return np.ones((size, size), np.uint8)


def to_rgb(y: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """0..255 colours of a stretch of a bt709 yuv420p picture, not rounded."""
    luma = (y.astype(np.float32) - 16.0) / 219.0
    cb, cr = ((p.repeat(2, 0).repeat(2, 1).astype(np.float32) - 128.0) / 224.0 for p in (u, v))
    red, blue = luma + 1.5748 * cr, luma + 1.8556 * cb
    green = (luma - _LUMA[0] * red - _LUMA[2] * blue) / _LUMA[1]
    return np.stack([red, green, blue], -1) * 255.0


def add_difference(planes: tuple[np.ndarray, ...], diff: np.ndarray) -> tuple[np.ndarray, ...]:
    """Add a colour difference (0..255) to stored planes. Where it is zero the stored numbers stay exactly as they were."""
    y, u, v = planes
    luma = diff @ _LUMA / 255.0
    cb, cr = (diff[..., 2] / 255.0 - luma) / 1.8556, (diff[..., 0] / 255.0 - luma) / 1.5748
    small = lambda p: p.reshape(p.shape[0] // 2, 2, p.shape[1] // 2, 2).mean((1, 3))  # noqa: E731
    put = lambda old, change: np.clip(np.rint(old.astype(np.float32) + change), 0, 255).astype(np.uint8)  # noqa: E731
    return put(y, luma * 219.0), put(u, small(cb) * 224.0), put(v, small(cr) * 224.0)


def window(text: list[int], width: int, height: int) -> tuple[int, int, int, int]:
    """The stretch of the picture that is looked at: the text and the screen around it, on even numbers."""
    x0, y0, x1, y1 = (int(n) for n in text)
    left, top = max(0, x0 - AROUND["left"]) // 2 * 2, max(0, y0 - AROUND["up"]) // 2 * 2
    right, bottom = min(width, x1 + AROUND["right"]) // 2 * 2, min(height, y1 + AROUND["down"]) // 2 * 2
    return left, top, right, bottom


def _planes(raw: bytes, width: int, height: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = np.frombuffer(raw, np.uint8)
    n, q = width * height, width * height // 4
    return a[:n].reshape(height, width), a[n:n + q].reshape(height // 2, width // 2), a[n + q:n + 2 * q].reshape(height // 2, width // 2)


def _cut(planes: tuple[np.ndarray, ...], win: tuple[int, int, int, int]) -> tuple[np.ndarray, ...]:
    x0, y0, x1, y1 = win
    y, u, v = planes
    return y[y0:y1, x0:x1], u[y0 // 2:y1 // 2, x0 // 2:x1 // 2], v[y0 // 2:y1 // 2, x0 // 2:x1 // 2]


def seen_most(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per pixel the value that comes back most often, and in which share of the samples. A screen comes back, wool does not."""
    best, share = np.zeros(samples.shape[1:], np.float32), np.zeros(samples.shape[1:3], np.float32)
    for one in samples:
        near = np.abs(samples - one).max(-1) < SAME
        votes = near.mean(0)
        better = votes > share
        mean = (samples * near[..., None]).sum(0) / np.maximum(near.sum(0), 1)[..., None]
        best, share = np.where(better[..., None], mean, best), np.where(better, votes, share)
    return best, share


def fit_empty(empty: np.ndarray, seen: np.ndarray, known: np.ndarray) -> np.ndarray:
    """The picture without him, made to match how the phone sees the screen while he is there: size, place, focus, brightness."""
    cv2 = _cv2()
    h, w = known.shape
    if known.sum() < 500:
        raise RuntimeError("still_screen: the screen is not seen often enough. Is the phone on a stand, and is the text box right?")

    def shown(size: float, dx: float, dy: float, focus: float) -> np.ndarray:
        turn = np.array([[size, 0, dx + (1 - size) * w / 2], [0, size, dy + (1 - size) * h / 2]], np.float32)
        img = _soft(empty, focus) if focus > 0.05 else empty.astype(np.float32)
        return cv2.warpAffine(img, turn, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def matched(at: tuple[float, ...]) -> tuple[float, np.ndarray]:
        img, out, off = shown(*at), [], 0.0
        for c in range(3):
            grid = np.stack([img[..., c][known], np.ones(int(known.sum()), np.float32)], 1)
            line, *_ = np.linalg.lstsq(grid, seen[..., c][known], rcond=None)
            out.append(img[..., c] * line[0] + line[1])
            off += float(np.abs(grid @ line - seen[..., c][known]).mean())
        return off / 3, np.stack(out, -1)

    at, steps = (1.0, 0.0, 0.0, 1.5), np.array([0.008, 4.0, 4.0, 1.0])
    best = matched(at)[0]
    for _ in range(7):
        moved = True
        while moved:
            moved = False
            for i in range(4):
                for sign in (-1, 1):
                    trial = tuple(a + (sign * steps[i] if k == i else 0.0) for k, a in enumerate(at))
                    off = matched(trial)[0] if trial[3] >= 0 else np.inf
                    if off < best - 1e-4:
                        best, at, moved = off, trial, True
        steps = steps / 2
    return matched(at)[1]


def text_showing(rgb: np.ndarray, text: np.ndarray, reach: int = 6) -> tuple[np.ndarray, np.ndarray]:
    """How much of the text shows at every pixel (1 free, 0 covered, between where a fast hand is a smear), and how badly that fits.

    In a small window the picture is compared with the text: does it get lighter where the letters are? Nine windows that lie beside
    and around the pixel are tried and the best fitting one counts, so his outline stays sharp.
    """
    cv2 = _cv2()
    mean = lambda a: cv2.blur(a, (2 * reach + 1, 2 * reach + 1), borderType=cv2.BORDER_REFLECT)  # noqa: E731
    beside = lambda a, dx, dy: cv2.warpAffine(  # noqa: E731
        a, np.array([[1, 0, dx], [0, 1, dy]], np.float32), a.shape[1::-1], flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
    mean_rgb, mean_text = mean(rgb), mean(text)
    both = (mean(rgb * text) - mean_rgb * mean_text).sum(-1)
    of_text = (mean(text * text) - mean_text * mean_text).sum(-1)
    of_rgb = (mean(rgb * rgb) - mean_rgb * mean_rgb).sum(-1)
    slope = np.clip(both / (of_text + 600.0), 0, 1)
    rest = np.maximum(of_rgb - 2 * slope * both + slope**2 * of_text, 0) / 3
    misfit, share = np.full(slope.shape, np.inf, np.float32), np.zeros(slope.shape, np.float32)
    for dx in (0, -reach, reach):
        for dy in (0, -reach, reach):
            s, r, v, a, b = (beside(m, dx, dy) for m in (slope, rest, of_text, mean_rgb, mean_text))
            own = ((rgb - a - s[..., None] * (text - b)) ** 2).mean(-1)
            cost = r + own + np.where(v < 1500, 2000.0, 0.0) + (20.0 if dx or dy else 0.0)
            better = cost < misfit
            misfit, share = np.where(better, cost, misfit), np.where(better, s, share)
    return cv2.medianBlur(share.astype(np.float32), 3), misfit


def _carried_on(rgb: np.ndarray, where: np.ndarray, near: float, far: float, little: float) -> tuple[np.ndarray, np.ndarray]:
    """The colours of some pixels carried on smoothly to all others, and how much of them is near."""
    weight = _soft(where, near) + little * _soft(where, far)
    colours = _soft(rgb * where[..., None], near) + little * _soft(rgb * where[..., None], far)
    return colours / np.maximum(weight, 1e-6)[..., None], weight


class Screen:
    """What the screen shows (known), the page without its text (page) and where the text is (text_at), inside the window."""

    def __init__(self, known: np.ndarray, sure: np.ndarray, text: tuple[int, int, int, int]):
        cv2 = _cv2()
        self.known = known.astype(np.float32)
        x0, y0, x1, y1 = text
        near = _soft(self.known, 1.0)
        dark = np.stack([cv2.erode(near[..., c], _box(41)) for c in range(3)], -1)
        stands_out = ((near - dark).max(-1) > TEXT_STANDS_OUT).astype(np.uint8)
        # The page: what lies between the letters and around them, carried on under them
        clear = (1 - cv2.dilate(stands_out, _box(9))).astype(np.float32)
        clear[: max(0, y0 - 70)] = 0
        weight = _soft(clear, 14)
        page = np.stack([_soft(self.known[..., c] * clear, 14) / np.maximum(weight, 1e-3) for c in range(3)], -1)
        good = weight > 0.02
        plain = np.array([page[..., c][good].mean() for c in range(3)], np.float32) if good.any() else dark.mean((0, 1))
        self.page = np.where(good[..., None], page, plain)
        here = np.zeros_like(stands_out)
        here[y0:y1, x0:x1] = stands_out[y0:y1, x0:x1]
        self.text_at = _soft(cv2.dilate(here, _box(9)), 1.8)
        self.above = max(0, y0 - 20)
        # A letter may stand a pixel off: a value between its neighbours still is the screen (two pixels where it is only fitted)
        low, high = (np.where(sure[..., None], turn(self.known, _box(3)), turn(self.known, _box(5))) for turn in (cv2.erode, cv2.dilate))
        give = np.where(sure[..., None], 0.0, FITTED_OFF_BY)
        self.low, self.high = low - give, high + give
        # Between page and letter any grey would pass, his jumper too: what counts there are the pixels with one plain colour
        self.tells = ((self.high - self.low).max(-1) < 70).astype(np.float32)
        self.tells_near = self._near(self.tells) + 1e-6
        letters = here.astype(bool) & (np.abs(self.known - self.page).max(-1) > LETTER)
        self.letters, self.white = letters & sure, letters & (self.known.min(-1) > WHITE)

    @staticmethod
    def _near(a: np.ndarray) -> np.ndarray:
        """What stands right around a pixel, and a little of what stands further off for places without any plain pixel."""
        cv2 = _cv2()
        return cv2.blur(a, (7, 7)) + 0.02 * cv2.blur(a, (25, 25))

    def shown_in(self, rgb: np.ndarray, fit: tuple[np.ndarray, np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Where this frame shows the screen and not him (or something in his hand), and the bits of letters right at his outline."""
        cv2 = _cv2()
        off = np.maximum(np.maximum(rgb - self.high, self.low - rgb), 0).max(-1)
        seen = (self._near(np.minimum(off, 60) * self.tells) / self.tells_near < OFF_BY).astype(np.uint8)
        # Dark wool can look like the dark page. Where letters have to show and none do, he stands before the screen
        seen = seen & (1 - self._letters_gone(*(fit or text_showing(rgb.astype(np.float32), self.known - self.page))))
        seen = 1 - _spots(seen, 0, SPECK).astype(np.uint8)
        # The screen hangs together with the page above the text; a grey patch on his jumper does not
        seen = _spots(cv2.morphologyEx(seen, cv2.MORPH_OPEN, _box(7)), 1, SPECK, touching=self.above).astype(np.uint8)
        close = cv2.dilate(seen, _box(25)) > 0
        same = (np.abs(rgb - self.known).max(-1) < 30) & self.letters
        crumbs = (same | (self.white & (rgb.min(-1) > WHITE))) & close & (seen == 0)
        return seen, crumbs.astype(np.uint8)

    @staticmethod
    def _letters_gone(slope: np.ndarray, misfit: np.ndarray) -> np.ndarray:
        cv2 = _cv2()
        return cv2.morphologyEx(((slope < 0.12) & (misfit < 700)).astype(np.uint8), cv2.MORPH_OPEN, _box(5))

    def quiet(self, rgb: np.ndarray, light: float) -> np.ndarray:
        """The difference that takes the text off this frame. light: how bright the screen is now, against the known picture."""
        cv2 = _cv2()
        rgb = rgb.astype(np.float32)
        fit = text_showing(rgb, ((self.known - self.page) * light).astype(np.float32))
        seen, crumbs = self.shown_in(rgb / light, fit)
        diff = self._around_wool(rgb, light, seen, crumbs)
        hand = _spots(((rgb[..., 0] - rgb[..., 2] > SKIN) & (rgb[..., 0] > 100)).astype(np.uint8), 1, HAND).astype(np.uint8)
        if hand.any():
            close = _soft(cv2.dilate(hand, _box(BY_HAND)), 6)[..., None]
            diff = close * self._around_a_hand(rgb, light, seen, fit) + (1 - close) * diff
        return np.where(np.abs(diff).max(-1, keepdims=True) < 0.5, 0.0, diff)

    def _around_wool(self, rgb: np.ndarray, light: float, seen: np.ndarray, crumbs: np.ndarray) -> np.ndarray:
        """At hair and jumper: whole letters where the screen is seen, and the bits of letters right at the outline."""
        cv2 = _cv2()
        share = _soft(cv2.dilate(seen, _box(3)), 1.3) * self.text_at
        inside = (_soft(cv2.erode(seen, _box(3)), 1.0) * self.text_at)[..., None]
        page = self.page * light
        edge = np.maximum(-share[..., None] * (self.known - self.page) * light, np.minimum(page - rgb, 0))  # never darker than the page
        diff = inside * (page - rgb) + (1 - inside) * edge
        bits = (_soft(cv2.dilate(crumbs, _box(5)), 1.0) * self.text_at)[..., None]
        return bits * (page - rgb) + (1 - bits) * diff

    def _around_a_hand(self, rgb: np.ndarray, light: float, seen: np.ndarray, fit: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
        """A hand moves fast, so the letters shine through its edge: only the share of them that shows is taken off."""
        cv2 = _cv2()
        text, page = ((self.known - self.page) * light).astype(np.float32), self.page * light
        strong = np.abs(text).max(-1)
        slope, misfit = fit
        covered = cv2.erode(((slope < 0.12) & (misfit < 700)).astype(np.uint8), _box(3)).astype(np.float32)
        his, near = _carried_on(rgb, covered, 5, 16, 0.001)
        # Right at the outline a pixel lies between his colour next to it and the known screen
        way = self.known * light - his
        far = (way**2).sum(-1)
        between = np.clip(((rgb - his) * way).sum(-1) / np.maximum(far, 1), 0, 1)
        share = np.where((misfit > 250) & (near > 2e-5) & (far > 70**2) & (strong > 12), between, slope)
        share = share * np.clip((share - 0.10) / 0.12, 0, 1)
        share = np.where(cv2.dilate((cv2.blur(share, (9, 9)) > 0.5).astype(np.uint8), _box(41)) > 0, share, 0)
        out = rgb - share[..., None] * text
        # The edge of his skin is never whiter than the skin next to it
        redder = his[..., 0] - his[..., 2]
        skin = (redder > SKIN - 5) & (near > 2e-5) & (strong > 40) & (cv2.dilate(share, _box(3)) > 0.05)
        out = np.where(skin[..., None], np.minimum(out, np.maximum(his, page) + 8), out)
        # Where the hand is only a smear all is smooth: what lies between and around the letters goes on under them
        tinted = _soft(rgb[..., 0] - rgb[..., 2] - (self.known[..., 0] - self.known[..., 2]) * light, 1.5) > TINT
        half = cv2.blur(((slope > 0.15) & ((slope < 0.85) | tinted)).astype(np.float32), (17, 17))
        smear = np.clip((half - 0.35) / 0.25, 0, 1) * np.clip((redder - SKIN + 15) / 15, 0, 1) * (near > 2e-5)
        smear = _soft(smear * (cv2.erode(seen, _box(25)) == 0), 2)[..., None]
        out = (1 - smear) * out + smear * _carried_on(rgb, (strong < 14).astype(np.float32), 4, 10, 0.01)[0]
        bare = seen & (cv2.dilate(tinted.astype(np.uint8), _box(5)) == 0)
        inside = (_soft(cv2.erode(bare.astype(np.uint8), _box(3)), 1.5) * self.text_at)[..., None]
        edge = np.maximum((out - rgb) * self.text_at[..., None], np.minimum(page - rgb, 0))
        return self._without_crumbs(rgb, rgb + inside * (page - rgb) + (1 - inside) * edge, strong) - rgb

    def _without_crumbs(self, rgb: np.ndarray, out: np.ndarray, strong: np.ndarray) -> np.ndarray:
        """Thin lines and dots that are left of the letters' outlines become what is around them; his own outline stays."""
        cv2 = _cv2()
        around = np.stack([cv2.medianBlur(np.clip(np.rint(out[..., c]), 0, 255).astype(np.uint8), 9) for c in range(3)], -1).astype(np.float32)
        at_letters = (cv2.dilate((strong > 12).astype(np.uint8), _box(5)) > 0) & (self.text_at > 0.05)
        odd = (np.abs(out - around).max(-1) > CRUMB) & at_letters & (np.abs(out - rgb).max(-1) > 3)
        put = _soft(cv2.dilate(odd.astype(np.uint8), _box(3)), 0.8)[..., None]
        return put * around + (1 - put) * out


def _spots(mask: np.ndarray, value: int, least: int, touching: int | None = None) -> np.ndarray:
    """The connected spots of a value that are large enough (and reach a given row)."""
    count, spot, stats, _ = _cv2().connectedComponentsWithStats((mask == value).astype(np.uint8), connectivity=4)
    keep = {i for i in range(1, count) if stats[i, 4] >= least}
    if touching is not None:
        keep &= {int(i) for i in np.unique(spot[touching])} - {0}
    return np.isin(spot, sorted(keep))


def light_now(rgb: np.ndarray, known: np.ndarray, sure: np.ndarray, before: float) -> float:
    """The phone's brightness wanders. How bright the screen is in this frame, from its bright parts that he leaves free."""
    seen = sure & (np.abs(rgb / before - known).max(-1) < 25) & (known.mean(-1) > 100)
    return before if seen.sum() < 200 else float(np.median(rgb[seen].mean(-1) / known[seen].mean(-1)))


def learn(samples: np.ndarray, empty: np.ndarray, text: tuple[int, int, int, int]) -> tuple[Screen, np.ndarray]:
    """What the screen shows, from frames with him and one picture without him."""
    cv2 = _cv2()
    seen, share = seen_most(samples)
    page_here = np.zeros(share.shape, bool)
    page_here[max(0, text[1] - 110):, :] = True  # only the page and its text: other parts of the screen have colours of their own
    fitted = fit_empty(empty, seen, (share > SEEN_OFTEN) & page_here)
    # A large thing that stands still for long (his neck) can come back as often as the screen does: then the fitted picture counts
    alike = _soft(np.abs(seen - fitted).max(-1), 4) < 30
    trust = _soft(cv2.erode(((share > SEEN_OFTEN) & alike).astype(np.uint8), _box(5)), 1.5)
    known = seen * trust[..., None] + fitted * (1 - trust[..., None])
    return Screen(known, trust > 0.9, text), trust > 0.9


def _start_worker(screen: Screen) -> None:
    global _SCREEN
    _SCREEN = screen
    _cv2().setNumThreads(1)  # one frame for each worker is quicker than all threads on one frame


def _quiet(rgb: np.ndarray, light: float) -> np.ndarray:
    return _SCREEN.quiet(rgb, light)


def _reader(src: Path, extra: list[str]) -> list[str]:
    return ["ffmpeg", "-v", "error", *extra, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]


def take_text_off(src: Path, dst: Path, empty_cmd: list[str], config: dict[str, Any], width: int, height: int, fps: int, frames: int) -> dict[str, Any]:
    """Write src again without the text on the screen behind him. empty_cmd: ffmpeg input and filter for the picture without him."""
    size = width * height * 3 // 2
    text = [int(n) for n in config["text"]]
    win = window(text, width, height)
    inner = (text[0] - win[0], text[1] - win[1], text[2] - win[0], text[3] - win[1])
    raw = subprocess.run(_reader(src, empty_cmd), capture_output=True, check=True).stdout
    if len(raw) < size:
        raise RuntimeError("still_screen: no picture at empty_at")
    empty = to_rgb(*_cut(_planes(raw[:size], width, height), win))

    pick = {int(i) for i in np.linspace(1, max(1, frames - 2), SAMPLES)}
    samples = []
    with subprocess.Popen(_reader(src, ["-i", str(src), "-frames:v", str(frames)]), stdout=subprocess.PIPE) as dec:
        assert dec.stdout is not None
        for i in range(frames):
            raw = dec.stdout.read(size)
            if len(raw) < size:
                break
            if i in pick:
                samples.append(to_rgb(*_cut(_planes(raw, width, height), win)))
    screen, sure = learn(np.stack(samples), empty, inner)

    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
         "-vf", AS_STORED, "-c:v", "libx264", "-preset", "medium", "-crf", "12", "-pix_fmt", "yuv420p",
         "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-movflags", "+faststart", str(dst)],
        stdin=subprocess.PIPE,
    )
    assert enc.stdin is not None
    light, done, changed = 1.0, 0, 0
    x0, y0, x1, y1 = win
    waiting: deque[tuple[tuple[np.ndarray, ...], Future]] = deque()

    def write_oldest() -> int:
        planes, work = waiting.popleft()
        diff = work.result()
        for plane, new, half in zip(planes, add_difference(_cut(planes, win), diff), (1, 2, 2)):
            plane[y0 // half:y1 // half, x0 // half:x1 // half] = new
        enc.stdin.write(b"".join(p.tobytes() for p in planes))
        return int(np.abs(diff).max() > 20)

    with ProcessPoolExecutor(AT_ONCE, initializer=_start_worker, initargs=(screen,)) as pool, \
            subprocess.Popen(_reader(src, ["-i", str(src)]), stdout=subprocess.PIPE) as dec:
        assert dec.stdout is not None
        while len(raw := dec.stdout.read(size)) == size:
            planes = tuple(p.copy() for p in _planes(raw, width, height))
            rgb = to_rgb(*_cut(planes, win))
            light = light_now(rgb, screen.known, sure, light)
            waiting.append((planes, pool.submit(_quiet, rgb, light)))
            done += 1
            if len(waiting) >= 2 * AT_ONCE:
                changed += write_oldest()
        while waiting:
            changed += write_oldest()
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError(f"still_screen: ffmpeg stopped with code {enc.returncode}")
    print(f"[still_screen] The text behind him is off in {changed} of {done} frames", flush=True)
    return {"frames": done, "changed": changed, "window": list(win)}
