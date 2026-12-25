"""Tests for taking the text off a screen behind him, and for the rule that nothing else in the picture changes."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(ENGINE_DIR / "tests"))

import privacy_blur
import still_screen
from schema import validate_plan
from test_headline_panel import base_plan

W, H, FPS, FRAMES = 540, 960, 30, 90
TEXT = [330, 470, 540, 545]
PAGE, WHITE, WALL = (38, 52, 48), (226, 206, 226), (110, 170, 90)
needs_opencv = unittest.skipUnless(importlib.util.find_spec("cv2"), "needs OpenCV (opencv-python-headless)")


def room(written: bool = True) -> np.ndarray:
    """A green wall, a dark page on a screen with a bright bar on top, two lines of text on it."""
    img = Image.new("RGB", (W, H), WALL)
    draw = ImageDraw.Draw(img)
    draw.rectangle([280, 250, W, 700], fill=PAGE)
    draw.rectangle([280, 250, W, 330], fill=(214, 206, 238))
    font = ImageFont.load_default(34)
    for y, line in ((474, "Coffee in Example Bay"), (508, "fresh every day")) if written else ():
        draw.text((336, y), line, font=font, fill=WHITE)
    return np.asarray(img)


def him(i: int) -> tuple[slice, slice]:
    """A grey jumper that sways in front of the lower left of the screen."""
    x = 300 + int(60 * np.sin(i / 9))
    return slice(500 + int(12 * np.cos(i / 7)), H), slice(60, x + 90)


def write(path: Path, frames: list[np.ndarray]) -> None:
    subprocess.run(privacy_blur.raw_writer(path, W, H, FPS), input=b"".join(f.tobytes() for f in frames), check=True)


def read(path: Path) -> np.ndarray:
    raw = subprocess.run(privacy_blur.raw_reader(path), capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3).astype(np.float32)


@needs_opencv
class TestStillScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        folder, wool = Path(cls.tmp.name), np.random.default_rng(3)
        empty, frames = room(), []
        for i in range(FRAMES):
            light = 1.0 + 0.04 * np.sin(i / 15)
            pic = np.clip(empty * light, 0, 255)
            rows, cols = him(i)
            pic[rows, cols] = np.clip(105 + wool.normal(0, 16, (H - rows.start, cols.stop - cols.start, 1)), 40, 170)
            frames.append(pic.astype(np.uint8))
        write(folder / "empty.mp4", [empty] * 3)
        write(folder / "in.mp4", frames)
        cls.report = still_screen.take_text_off(
            folder / "in.mp4", folder / "out.mp4", ["-ss", "0.03", "-i", str(folder / "empty.mp4"), "-frames:v", "1"], {"text": TEXT}, W, H, FPS, FRAMES)
        cls.before, cls.after = read(folder / "in.mp4"), read(folder / "out.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_letter_is_left_in_any_frame(self):
        self.assertEqual(self.report["frames"], FRAMES)
        for i in range(FRAMES):
            cols = him(i)[1]
            free = self.after[i, TEXT[1]:TEXT[3], max(TEXT[0], cols.stop + 6):TEXT[2]]
            self.assertGreater(self.before[i, TEXT[1]:TEXT[3], max(TEXT[0], cols.stop + 6):TEXT[2]].max(), 190)
            self.assertLess(np.percentile(free.max(-1), 99.8), 85, i)

    def test_he_is_not_touched(self):
        looked = 0
        for i in range(FRAMES):
            rows, cols = him(i)
            if cols.stop - 8 < TEXT[0] + 10:
                continue  # he stands beside the text
            looked += 1
            own = (slice(max(rows.start + 8, TEXT[1]), TEXT[3]), slice(TEXT[0], cols.stop - 8))
            self.assertLess(np.abs(self.after[i][own] - self.before[i][own]).mean(), 3.0, i)
        self.assertGreater(looked, 40)

    def test_the_rest_of_the_picture_keeps_its_colours(self):
        for i in (0, 30, 60, 89):
            for part in ((slice(0, 240), slice(0, W)), (slice(260, 320), slice(400, W)), (slice(720, H), slice(0, W))):
                change = (self.after[i][part] - self.before[i][part]).mean((0, 1))
                self.assertLess(np.abs(change).max(), 0.6, (i, part, change))

    def test_untouched_numbers_stay_exactly_the_same(self):
        rng = np.random.default_rng(1)
        planes = tuple(rng.integers(16, 235, shape, dtype=np.uint8) for shape in ((40, 60), (20, 30), (20, 30)))
        diff = np.zeros((40, 60, 3), np.float32)
        diff[10:20, 10:20] = -30
        new = still_screen.add_difference(planes, diff)
        self.assertTrue(np.array_equal(new[0][20:], planes[0][20:]) and np.array_equal(new[1][10:], planes[1][10:]))
        self.assertFalse(np.array_equal(new[0][10:20, 10:20], planes[0][10:20, 10:20]))

    def test_a_box_beside_the_screen_is_refused(self):
        samples = np.random.default_rng(2).uniform(0, 255, (8, 60, 60, 3)).astype(np.float32)
        with self.assertRaises(RuntimeError):
            still_screen.learn(samples, samples[0], (10, 20, 50, 40))


@needs_opencv
class TestHandInFrontOfTheText(unittest.TestCase):
    """A hand in front of the text: no dark bites around it, and no bits of the old letters."""

    def setUp(self):
        x0, y0, x1, y1 = still_screen.window(TEXT, W, H)
        as_seen = lambda written: still_screen._soft(room(written)[y0:y1, x0:x1], 1.2)  # noqa: E731
        self.known, self.plain = as_seen(True), as_seen(False)
        inner = (TEXT[0] - x0, TEXT[1] - y0, TEXT[2] - x0, TEXT[3] - y0)
        self.box = (slice(inner[1], inner[3]), slice(inner[0], inner[2]))
        self.screen = still_screen.Screen(self.known, np.ones(self.known.shape[:2], bool), inner)

    def off_by(self, blur: float, middle: float) -> tuple[np.ndarray, np.ndarray]:
        """How far the result is from the same hand in front of a page without text, and where the hand stands."""
        rows, cols = np.mgrid[: self.known.shape[0], : self.known.shape[1]]
        hand = still_screen._soft((np.abs(cols - middle - 0.2 * (rows - 260)) < 38).astype(np.float32), blur)[..., None]
        skin = np.array([206, 128, 98], np.float32) + 10 * np.sin(rows / 23)[..., None]
        shown, wanted = (hand * skin + (1 - hand) * back for back in (self.known, self.plain))
        return np.abs(shown + self.screen.quiet(shown.astype(np.float32), 1.0) - wanted)[self.box].mean(-1), hand[self.box][..., 0]

    def test_a_still_hand_keeps_its_edge(self):
        for middle in (100, 140, 190):
            off, hand = self.off_by(1.5, middle)
            self.assertLess(off[hand > 0.98].max(), 5, middle)
            self.assertLess(off.mean(), 1, middle)
            self.assertLess(np.percentile(off[(hand > 0.02) & (hand < 0.98)], 90), 15, middle)

    def test_a_hand_that_is_only_a_smear_shows_no_letters(self):
        for middle in (100, 140, 190):
            off, hand = self.off_by(14, middle)
            self.assertLess(off.mean(), 3, middle)
            self.assertLess(np.percentile(off, 95), 14, middle)

    def test_wool_as_dark_as_the_page_stays_whole(self):
        """The shadow side of his collar is as dark as the page of the screen, and a bite was taken out of it."""
        rows, cols = np.mgrid[: self.known.shape[0], : self.known.shape[1]]
        # Thin letters have no pixel of one plain colour in their middle: only the page between them tells who stands there
        self.screen.tells = self.screen.tells * (np.abs(self.known - self.plain).max(-1) < 12)
        self.screen.tells_near = self.screen._near(self.screen.tells) + 1e-6
        for middle in (140, 180, 230):
            his = cols + 0.4 * (rows - 260) < middle
            wool = self.plain + 15 * np.sign(np.sin(rows / 1.7 + cols / 5))[..., None] * (np.abs(np.sin(cols / 9)) > 0.5)[..., None]
            shown = np.where(his[..., None], wool, self.known).astype(np.float32)
            change = np.abs(self.screen.quiet(shown, 1.0)).max(-1)
            deep = still_screen._soft(his.astype(np.float32), 6) > 0.99
            self.assertGreater((deep[self.box]).sum(), 1500, middle)
            self.assertLess(change[self.box][deep[self.box]].mean(), 1.0, middle)
            free = still_screen._soft(his.astype(np.float32), 6) < 0.01
            left = np.abs(shown + self.screen.quiet(shown, 1.0) - self.plain)[self.box][free[self.box]]
            self.assertLess(left.mean(), 3.0, middle)


class TestPlan(unittest.TestCase):
    def errors(self, **cfg) -> list[str]:
        plan = {**base_plan(), "still_screen": {"enabled": True, "empty_at": 1.0, "text": [700, 800, 1080, 900], **cfg}}
        return [e for e in validate_plan(plan, Path("."), check_files=False).errors if "still_screen" in e]

    def test_good_and_bad_settings(self):
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.errors(enabled=False, text=None), [])
        for bad in ({"empty_at": None}, {"empty_at": -1}, {"empty_at": True}, {"text": [0, 0, 10]}, {"text": [900, 800, 700, 900]}, {"text": [700, 800, 1200, 900]}):
            self.assertTrue(self.errors(**bad), bad)

    def test_not_together_with_the_blur_or_with_two_crops(self):
        plan = {**base_plan(), "still_screen": {"enabled": True, "empty_at": 1.0, "text": [700, 800, 1080, 900]}}
        blurred = {**plan, "privacy_blur": {"enabled": True, "regions": [{"x0": 1, "y0": 1, "x1": 9, "y1": 9}]}}
        self.assertTrue(any("one of them" in e for e in validate_plan(blurred, Path("."), check_files=False).errors))
        first = plan["pieces"][0]
        cropped = {**plan, "pieces": [{**first, "crop": {"x": 0, "y": 0, "w": 540, "h": 960}}, *plan["pieces"][1:], {**first, "id": "extra"}]}
        self.assertTrue(any("same crop" in e for e in validate_plan(cropped, Path("."), check_files=False).errors))

    def test_a_change_of_the_new_part_makes_his_picture_again(self):
        recipe = (ENGINE_DIR / "spine.py").read_text(encoding="utf-8").split("def _recipe", 1)[1].split("def _already_made", 1)[0]
        self.assertIn('"still_screen.py"', recipe)


class TestBlurKeepsColours(unittest.TestCase):
    def test_reading_and_writing_frames_changes_no_colour(self):
        """Numbers are rounded and not cut off: cut off, every pass makes the whole picture two steps darker."""
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a.mp4", Path(tmp) / "b.mp4"
            bars = np.concatenate([np.full((H // 4, W, 3), c, np.uint8) for c in ((198, 140, 110), (96, 160, 84), (92, 92, 94), (230, 228, 224))], 0)
            write(first, [bars] * 4)
            seen = read(first)
            write(second, [f.astype(np.uint8) for f in seen])
            again = read(second)
            for k in range(4):
                part = slice(k * H // 4 + 20, (k + 1) * H // 4 - 20)
                self.assertLess(np.abs((again[1, part] - seen[1, part]).mean((0, 1))).max(), 0.6)
                self.assertLess(np.abs(seen[1, part].mean((0, 1)) - bars[part].mean((0, 1))).max(), 1.6)


if __name__ == "__main__":
    unittest.main()
