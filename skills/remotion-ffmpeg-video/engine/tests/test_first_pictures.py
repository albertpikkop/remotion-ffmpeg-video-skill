"""Scenes that begin with a flash, on drawn footage."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ENGINE_DIR), str(ENGINE_DIR / "tests")]

import first_pictures
from made_up import wall, write_video


class TestFirstPictures(unittest.TestCase):
    def looked_at(self, greys: list[int], **how) -> str | None:
        with tempfile.TemporaryDirectory() as folder:
            clip = write_video(Path(folder) / "scene.mp4", [wall(108, 192, (g, g, g)) for g in greys])
            return first_pictures.look(clip, "door", how.get("start_s", 3.0), how.get("speed", 1.0), 30)

    def test_a_light_first_picture_stops(self):
        with self.assertRaisesRegex(first_pictures.SceneFlashes, "lighter.*start_s 3.07"):
            self.looked_at([140] + [113] * 20)

    def test_a_new_brightness_after_the_cut_is_a_warning_with_a_later_start(self):
        self.assertRegex(self.looked_at([113] * 5 + [102] * 15), "0.17 s after the cut.*start_s 3.20")

    def test_calm_and_slowly_changing_scenes_pass(self):
        self.assertIsNone(self.looked_at([113] * 20))
        self.assertIsNone(self.looked_at(list(range(100, 140, 2))))


if __name__ == "__main__":
    unittest.main()
