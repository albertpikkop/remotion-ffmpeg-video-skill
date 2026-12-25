"""Tests with the real template: a small video is really drawn, and the checks are tried on what comes out.

They need the Remotion packages on this machine and take half a minute (the render and the single pictures are made at
the same time). Without the packages they are left out.
"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(ENGINE_DIR / "tests"))

import made_up
import spine
from qa import evaluate_caption_opacity
from remotion_env import find_local_remotion_node_modules
from test_headline_panel import CHEST, words

WALL, SCENE = made_up.WALL, (180, 192, 208)
DARK_WALL = (46, 50, 58)
CARD_AT = 10  # the frame on which the last card starts after large words
INTO_THE_CARD = [(wall, style, CARD_AT + n) for wall in ("spine", "dark") for style, steps in (("light", (-1, 0, 1, 3, 6)), ("dark", (0,))) for n in steps]
CAPTION_TOP = 1300


def has_remotion() -> bool:
    try:
        return find_local_remotion_node_modules().is_dir()
    except FileNotFoundError:
        return False


def pictures_of(video: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", "scale=in_color_matrix=bt709:in_range=tv:flags=accurate_rnd+full_chroma_int,format=rgb24",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 1920, 1080, 3)


# One browser for all single pictures: what "remotion still" does, without starting a new one every time
DRAW_ALL = """
import {openBrowser, renderStill, selectComposition} from '@remotion/renderer';
import {readFileSync} from 'node:fs';
const [serveUrl, list] = process.argv.slice(1);
const puppeteerInstance = await openBrowser('chrome');
for (const {inputProps, frame, output} of JSON.parse(readFileSync(list, 'utf8'))) {
  const composition = await selectComposition({serveUrl, id: 'Reel', inputProps, puppeteerInstance});
  await renderStill({composition, serveUrl, output, frame, inputProps, puppeteerInstance});
}
await puppeteerInstance.close({silent: true});
"""


def run_in(reel: Path, *command: str) -> None:
    done = subprocess.run(command, cwd=reel, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"{command[0]} stopped: {(done.stderr or done.stdout)[-1500:]}")


MADE: dict = {}  # name: (folder, what is being made in it)


def setUpModule():
    if not has_remotion():
        return
    folders = [tempfile.TemporaryDirectory() for _ in range(2)]
    for folder in folders:
        unittest.addModuleCleanup(folder.cleanup)
    pool = ThreadPoolExecutor(max_workers=2)
    unittest.addModuleCleanup(pool.shutdown)  # runs first: both are done before their folders go
    for name, make, folder in zip(("render", "pictures"), (TestARealRender.make, TestSinglePictures.make), (Path(f.name) for f in folders)):
        MADE[name] = (folder, pool.submit(make, folder))


@unittest.skipUnless(has_remotion(), "needs the Remotion packages")
class TestARealRender(unittest.TestCase):
    """A light wall and a light scene, one caption, and a cutaway that starts and ends between two frames."""

    TEXT = "Fresh ==beans== today"
    PLAN = {
        "name": "small-reel", "source": {"path": "raw.mp4"}, "pieces": [{"id": "p1", "start": 0.0, "end": 1.3}], "end_hold_s": 0.3, "caption_y": CAPTION_TOP,
        "broll": [{"id": "scene", "path": "scene.mp4", "speed": 1.0}],
        "shots": [{"t0": 0.0, "t1": 0.55, "kind": "talking", "scaleFrom": 1.0, "scaleTo": 1.0}, {"t0": 0.55, "t1": 1.0433, "kind": "broll_full", "clip": "scene"},
                  {"t0": 1.0433, "t1": 1.6, "kind": "talking", "scaleFrom": 1.0, "scaleTo": 1.0}],
        "captions": [{"t0": 0.0, "t1": 1.5, "text": TEXT}], "theme": {"captionColor": "#FAF1E4", "highlight": "#E78B2F"},
    }

    @classmethod
    def make(cls, folder: Path) -> dict:
        for name, colour in (("raw", WALL), ("scene", SCENE)):
            picture = "color=c=0x{:02X}{:02X}{:02X}".format(*colour)
            made_up.write_recording(folder / f"{name}.mp4", [(0.2, 0.7), (0.8, 1.2)], 2.0, (1080, 1920), picture=picture)
        with contextlib.redirect_stdout(io.StringIO()):
            return spine.build_and_render(cls.PLAN, folder, folder / "out", concurrency=4)

    @classmethod
    def setUpClass(cls):
        cls.plan, cls.folder, cls.done = cls.PLAN, MADE["render"][0], MADE["render"][1].result()
        cls.frames = pictures_of(cls.done["final_mp4"])

    def test_no_black_picture_where_the_cutaway_ends(self):
        light = self.frames[:, :1200].mean((1, 2, 3))
        self.assertEqual(len(light), 48)
        self.assertGreater(light.min(), 180, f"frame {int(light.argmin())} is dark: {light.round().tolist()}")
        seen = ["scene" if np.abs(f[600, 540].astype(int) - SCENE).max() < 12 else "wall" for f in self.frames]
        self.assertEqual(seen, ["wall"] * 17 + ["scene"] * 14 + ["wall"] * 17, "0.55 s is frame 16.5, 1.0433 s is frame 31.3")

    def letters(self) -> tuple[np.ndarray, tuple[int, int, int, int]]:
        """One picture with the caption, and the edges of its letters."""
        picture = self.frames[10].astype(int)
        band = picture[CAPTION_TOP:CAPTION_TOP + 90]
        found = (np.abs(band - (250, 241, 228)).max(-1) < 30) | (np.abs(band - (231, 139, 47)).max(-1) < 30)
        rows, cols = np.nonzero(found)
        return picture, (cols.min(), CAPTION_TOP + rows.min(), cols.max(), CAPTION_TOP + rows.max())

    def test_nothing_lies_under_the_caption_but_his_picture(self):
        picture, (left, top, right, bottom) = self.letters()
        middle = (top + bottom) // 2
        for name, (x, y) in {"left of it": (left - 24, middle), "right of it": (right + 24, middle), "over it": ((left + right) // 2, top - 24), "under it": ((left + right) // 2, bottom + 28)}.items():
            self.assertLess(np.abs(picture[y, x] - WALL).max(), 16, f"{name}: {picture[y, x]} instead of {WALL}")

    def test_the_soft_shadow_round_the_letters_is_still_there(self):
        picture, (left, top, _, bottom) = self.letters()
        close = picture[(top + bottom) // 2, left - 6:left - 2].mean()
        self.assertLess(close, 0.75 * np.mean(WALL), "close to the letters the wall is darker")

    def test_the_picture_keeps_its_colours(self):
        filmed, scene = (pictures_of(self.folder / f"{name}.mp4")[0][200:1100].reshape(-1, 3).mean(0) for name in ("raw", "scene"))
        for frame, colour in ((5, filmed), (24, scene), (40, filmed)):
            shift = self.frames[frame][200:1100].reshape(-1, 3).mean(0) - colour
            self.assertLess(np.abs(shift).max(), 4.0, (frame, shift))  # the drawing step makes it 2 to 3 of 255 darker

    def test_the_caption_check_finds_these_letters_and_misses_them_without(self):
        found = evaluate_caption_opacity(self.done["final_mp4"], self.plan)
        self.assertTrue(found["passed"], found["violations"])
        self.assertGreater(found["least_letter_match"], 0.6, "the letters stand where they were worked out")
        self.assertFalse(evaluate_caption_opacity(self.folder / "out" / "reel" / "public" / "spine.mp4", self.plan)["passed"])
        other = {**self.plan, "captions": [{"t0": 0.0, "t1": 1.5, "text": "Fresh milk today"}]}
        self.assertFalse(evaluate_caption_opacity(self.done["final_mp4"], other)["passed"])


@unittest.skipUnless(has_remotion(), "needs the Remotion packages")
class TestSinglePictures(unittest.TestCase):
    """The template is packed once, then every picture takes a second."""

    CARDS = {
        "dark": {"mode": "end_card", "style": "dark", "tagline": "Good coffee ==every morning==", "title": "Free tasting on ==Friday==", "sub": "Bring a friend", "url": "Book a table"},
        "light": {"mode": "end_card", "badge": "New", "title": "Free ==tasting== on Friday", "sub": "Bring a friend", "url": "Book a table", "phone": "+1 555 010 0199"},
        "low strip": {"mode": "lower_pill", "title": "Free ==tasting==", "url": "Book a table"},
        "top strip": {"mode": "top_card", "badge": "New", "title": "Free ==tasting==", "phone": "+1 555 010 0199", "handle": "@northside.example"},
    }
    FRAMES = 30
    ON_HIM = {  # everything with its own paper or frame that stands on the footage
        "window": {"shots": [{"t0": 0.0, "t1": 1.0, "kind": "pip_broll_over_speaker", "clip": "scene"}]},
        "his window": {"shots": [{"t0": 0.0, "t1": 1.0, "kind": "pip_speaker_over_broll", "clip": "wall"}]},
        "fact card": {"factCards": [{"t0": 0.0, "t1": 2.0, "headline": "Fresh beans", "sub": "every morning", "top": 300}]},
        "list cards": {"memoryPoints": {"enabled": True, "layout": "side_stack", "items": [{"t0": 0.0, "text": "Fresh beans"}, {"t0": 0.1, "text": "Clean water"}]}},
        "list band": {"memoryPoints": {"enabled": True, "layout": "top_band", "items": [{"t0": 0.0, "text": "Fresh beans"}]}},
    }

    @classmethod
    def make(cls, folder: Path) -> dict[str, Path]:
        reel = spine.prepare_remotion_workspace(folder)
        for name, colour in (("spine", WALL), ("clips/wall", WALL), ("dark", DARK_WALL), ("clips/scene", SCENE)):
            made_up.write_video(reel / "public" / f"{name}.mp4", [made_up.wall(1080, 1920, colour)] * (cls.FRAMES + 2))
        run_in(reel, str(reel / "node_modules" / ".bin" / "remotion"), "bundle", "src/index.ts", "--out-dir", str(folder / "packed"))
        jobs = {**{name: (cls.props(endCta={"enabled": True, "start_s": 0.0, **card}), cls.FRAMES - 1) for name, card in cls.CARDS.items()},
                **{name: (cls.props(**more), cls.FRAMES - 1) for name, more in cls.ON_HIM.items()},
                **{f"cutaway {frame}": (cls.props(shots=cls.cutaway(), headlinePanel=cls.panel()), frame) for frame in (9, 10, 11)},
                **{f"{wall} to {style} {frame}": (cls.last_card(wall, style), frame) for wall, style, frame in INTO_THE_CARD}}
        pictures = {name: folder / f"{name}.png" for name in jobs}
        asked = [{"inputProps": props, "frame": frame, "output": str(pictures[name])} for name, (props, frame) in jobs.items()]
        (folder / "jobs.json").write_text(json.dumps(asked), encoding="utf-8")
        run_in(reel, "node", "--input-type=module", "-e", DRAW_ALL, str(folder / "packed"), str(folder / "jobs.json"))
        return pictures

    @classmethod
    def setUpClass(cls):
        cls.pictures = MADE["pictures"][1].result()

    @classmethod
    def props(cls, **more) -> dict:
        return {"fps": 30, "width": 1080, "height": 1920, "durationInFrames": cls.FRAMES, "spineFile": "spine.mp4", "captionY": 1255, "faceTrack": [[0.0, 540, 844]],
                "shots": [{"t0": 0.0, "t1": 1.0, "kind": "talking"}], "factCards": [], "captions": [], "endCta": None, **more}

    @staticmethod
    def cutaway() -> list[dict]:
        return [{"t0": 0.0, "t1": 0.35, "kind": "broll_full", "clip": "scene"}, {"t0": 0.35, "t1": 1.0, "kind": "talking"}]  # 0.35 s is frame 10.5

    @classmethod
    def last_card(cls, wall: str, style: str) -> dict:
        """Large words, then the last card, as the render hands it to the template."""
        import end_card

        start = CARD_AT / 30
        card = {"enabled": True, "mode": "end_card", "style": style, "title": "Free tasting on Friday", "url": "Book a table", "start_s": start}
        return cls.props(spineFile=f"{wall}.mp4", headlinePanel=cls.panel(start), endCta={**card, **end_card.timing({"fps": 30, "end_cta": card})})

    @staticmethod
    def panel(end: float = 1.0) -> dict:
        import headline_panel

        page = {"kind": "phrase", "t0": 0.0, "t1": end, "box": CHEST, "ink": "light", "words": words("Good coffee", 0.0)}
        return headline_panel.panel_props({"fps": 30, "headline_panel": {"enabled": True, "pages": [page]}})

    def test_every_card_stands_where_it_was_worked_out(self):
        import end_card

        for name, card in self.CARDS.items():
            plan = {"fps": 30, "width": 1080, "height": 1920, "end_cta": {"start_s": 0.0, **card}}
            found = end_card.look(self.pictures[name], plan, 1255, 0)
            self.assertTrue(found["passed"], (name, found["violations"]))
            self.assertEqual(found["checked"], len([p for p in end_card.parts_of(plan, 1255) if not p.field]))

    def test_a_card_with_a_line_more_than_was_drawn_fails(self):
        import end_card

        for name, card in self.CARDS.items():
            taller = {**card, "title": "Free tasting on Friday for everybody who comes by before noon"}
            plan = {"fps": 30, "width": 1080, "height": 1920, "end_cta": {"start_s": 0.0, **taller}}
            self.assertFalse(end_card.look(self.pictures[name], plan, 1255, 0)["passed"], name)
        bare = {"fps": 30, "width": 1080, "height": 1920, "end_cta": {"start_s": 0.0, **self.CARDS["low strip"]}}
        self.assertFalse(end_card.look(self.pictures["cutaway 11"], bare, 1255, 0)["passed"], "there is no card on this picture")

    def light(self, name: str) -> float:
        """How light a picture is in the video, where black is what nothing was drawn on."""
        drawn = Image.open(self.pictures[name]).convert("RGBA")
        return float(np.asarray(Image.alpha_composite(Image.new("RGBA", drawn.size, "black"), drawn).convert("L")).mean())

    def test_no_black_picture_between_large_words_and_the_last_card(self):
        """The light card comes up over his last picture, never over nothing."""
        for wall in ("spine", "dark"):
            his, card = self.light(f"{wall} to light {CARD_AT - 1}"), self.light(f"{wall} to light {CARD_AT + 6}")
            self.assertGreater(card, 200, "the card stands completely")
            seen = [self.light(f"{wall} to light {CARD_AT + n}") for n in (0, 1, 3)]
            self.assertGreater(min(seen), min(his, card) - 6, f"{wall}: {his:.0f} on his picture, then {[round(v) for v in seen]}, then the card at {card:.0f}")
            self.assertEqual(seen, sorted(seen), f"{wall}: it only gets lighter")
            picture = np.asarray(Image.open(self.pictures[f"{wall} to dark {CARD_AT}"]).convert("RGB")).astype(int)
            self.assertLess(np.abs(picture[1500:] - (14, 16, 20)).max(), 6, "the dark card covers everything from its first picture")

    def test_windows_and_cards_throw_no_shadow_on_the_footage(self):
        """Next to a white border or paper the wall is as light as everywhere else."""
        for name in [*self.ON_HIM, "low strip", "top strip"]:
            share = np.asarray(Image.open(self.pictures[name]).convert("RGB")).astype(float) / WALL
            darker = (share.max(-1) < 0.96) & (share.min(-1) > 0.55) & (np.ptp(share, axis=-1) < 0.03)  # the wall in a shadow; letters are darker
            self.assertLess(darker.mean(), 0.001, f"{name}: {100 * darker.mean():.2f} % of the screen is wall in a shadow")

    def test_large_words_over_a_cutaway_that_ends_between_two_frames(self):
        """Python and the template have to round a half frame the same way: up."""
        for frame, colour in ((9, SCENE), (10, SCENE), (11, WALL)):
            seen = np.asarray(Image.open(self.pictures[f"cutaway {frame}"]).convert("RGB")).astype(int)[300:900].reshape(-1, 3).mean(0)
            self.assertLess(np.abs(seen - colour).max(), 6, (frame, seen))


if __name__ == "__main__":
    unittest.main()
