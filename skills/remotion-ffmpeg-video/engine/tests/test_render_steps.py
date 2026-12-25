"""Tests for the steps before the template draws: his voice on his lips, true colours, and what the template is told."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(ENGINE_DIR / "tests"))

import made_up
import spine
from color_convert import apple_converter_available
from test_headline_panel import words

RATE = 48000


def sound_of(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def late_by(sound: np.ndarray, voice: np.ndarray) -> int:
    """By how many samples the voice comes later in the sound than it was spoken."""
    size = 2 * max(len(sound), len(voice))
    match = np.fft.irfft(np.fft.rfft(sound, size) * np.conj(np.fft.rfft(voice, size)), size)
    at = int(np.argmax(match))
    return at if at < size // 2 else at - size


def first_picture(path: Path, size: tuple[int, int]) -> np.ndarray:
    """The first picture, read as what it is: HD colours (bt709)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", f"setparams=colorspace=bt709,scale={size[0]}:{size[1]}:flags=area:in_color_matrix=bt709:"
                          "in_range=tv,format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3).astype(float)


class RenderCase(unittest.TestCase):
    """The real render up to the moment at which the template would start to draw."""

    SAID = [(0.3, 1.0), (1.12, 1.9), (2.05, 2.9)]
    CARD = {"mode": "end_card", "style": "dark", "start_s": 2.9, "title": "Free tasting", "url": "Book now"}

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def plan(self, **more) -> dict:
        return {"name": "small-reel", "width": 270, "height": 480, "source": {"path": "raw.mp4"}, "pieces": [{"id": "p1", "start": 0.2, "end": 3.0}], "end_hold_s": 0.8,
                "broll": [{"id": "scene", "path": "scene.mp4", "speed": 1.0}],
                "shots": [{"t0": 0.0, "t1": 1.25, "kind": "talking"}, {"t0": 1.25, "t1": 2.31, "kind": "broll_full", "clip": "scene", "faceBox": "none"}, {"t0": 2.35, "t1": 3.6, "kind": "talking"}],
                "captions": [{"t0": 0.1, "t1": 2.7, "text": "Fresh beans"}], "end_cta": self.CARD, **more}

    def prepared(self, plan: dict) -> tuple[dict, dict]:
        """The answer of the render, and what it hands to the template."""
        def workspace(workdir: Path) -> Path:
            (workdir / "reel" / "public" / "clips").mkdir(parents=True, exist_ok=True)
            return workdir / "reel"

        with mock.patch.object(spine, "prepare_remotion_workspace", side_effect=workspace), contextlib.redirect_stdout(io.StringIO()):
            done = spine.build_and_render(plan, self.folder, self.folder / "out", preview_only=True)
        return done, json.loads(done["reel_props_path"].read_text(encoding="utf-8"))


class TestBeforeTheTemplateDraws(RenderCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        made_up.write_recording(cls.folder / "raw.mp4", cls.SAID, 3.4)
        made_up.write_clip(cls.folder / "scene.mp4", "testsrc2", 3.0)
        cls.done, cls.told = cls("test_no_filter_makes_his_voice_late").prepared(cls("test_no_filter_makes_his_voice_late").plan())
        cls.finished, cls.spoken = (sound_of(cls.folder / "out" / "work" / name) for name in ("final_audio.wav", "dry_spine.wav"))

    def test_no_filter_makes_his_voice_late(self):
        self.assertLessEqual(abs(late_by(self.finished, self.spoken)), 24, "more than half a thousandth of a second")
        recorded = sound_of(self.folder / "raw.mp4")
        self.assertLessEqual(abs(late_by(self.finished, recorded) + round(0.2 * RATE)), 48, "the piece starts at 0.2 s of the recording")

    def test_the_sound_is_as_long_as_the_picture(self):
        self.assertEqual(len(self.finished), round(self.done["timeline_map"]["total_frames"] / 30 * RATE))

    def test_a_last_card_is_drawn_unless_the_plan_switches_it_off(self):
        self.assertNotIn("enabled", self.CARD)
        self.assertIs(self.told["endCta"]["enabled"], True)
        self.assertEqual((self.told["endCta"]["mode"], self.told["endCta"]["title"]), ("end_card", "Free tasting"))
        self.assertIsNone(self.prepared(self.plan(end_cta={**self.CARD, "enabled": False}))[1]["endCta"])

    def test_every_shot_lasts_until_the_next_one(self):
        """The plan leaves 0.04 s between two shots, which the check allows. Such a gap was one black picture."""
        shots = self.told["shots"]
        self.assertEqual([s["t1"] for s in shots], [*(s["t0"] for s in shots[1:]), self.done["timeline_map"]["total_seconds"]])

    def test_nothing_is_said_about_a_box_behind_the_captions(self):
        self.assertNotIn("captionStyle", self.told)

    def test_what_was_seen_in_a_scene_reaches_the_final_check_and_not_the_template(self):
        import faces

        page = {"kind": "phrase", "t0": 0.0, "t1": 2.7, "box": [10, 300, 260, 380], "words": words("Good coffee", 0.1)}
        plan = self.plan(captions=[], headline_panel={"enabled": True, "face_box": [100, 60, 200, 160], "pages": [page]})
        del plan["shots"][1]["faceBox"]
        with mock.patch.object(faces, "available", return_value=True), mock.patch.object(faces, "find", side_effect=lambda pictures: [[[200, 500, 400, 700]]] * len(pictures)):
            done, told = self.prepared(plan)
        self.assertTrue(done["effective_plan"]["shots"][1]["facesSeen"])
        self.assertNotIn("facesSeen", json.dumps(told))


class TestAnHdClipWithoutColourTags(RenderCase):
    """Many clips do not say how their colours are stored. HD is HD: nothing may move because of that."""

    BANDS = ("0xC08468", "0xA5E0BE", "0xB4B9BA", "0x7A2436")  # skin, mint wall, white shirt, red stripe

    def silent_clip(self, name: str, size: tuple[int, int], tags: tuple[str, ...] = ()) -> Path:
        width, height = size
        inputs = [part for colour in self.BANDS for part in ("-f", "lavfi", "-i", f"color=c={colour}:s={width}x{height // 4}:r=30:d=3.4")]
        out = self.folder / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-filter_complex",
                        "[0][1][2][3]vstack=4,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=colorspace=unknown:color_primaries=unknown:color_trc=unknown[v]",
                        "-map", "[v]", "-map", "4:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "4", *tags, "-c:a", "aac", str(out)],
                       input=made_up.voice(self.SAID, 3.4).tobytes(), check=True)
        return out

    def test_its_colours_do_not_move_on_him_or_in_a_scene(self):
        for name in ("raw.mp4", "scene.mp4"):
            self.assertIsNone(spine.probe_video(self.silent_clip(name, (720, 1280)))["color_space"])
        self.prepared(self.plan(width=720, height=1280))
        public, small = self.folder / "out" / "reel" / "public", (18, 32)
        middle = [n * 8 + 4 for n in range(4)]
        for source, made in (("raw.mp4", public / "spine.mp4"), ("scene.mp4", public / "clips" / "scene.mp4")):
            shift = (first_picture(made, small) - first_picture(self.folder / source, small))[middle]
            self.assertLessEqual(np.abs(shift).max(), 1.5, (source, shift.mean(1)))

    def test_only_hd_clips_that_say_nothing_get_the_note(self):
        def note(**more) -> str:
            return spine.colour_note({"width": 1080, "height": 1920, "is_hdr": False, "color_space": None, "color_primaries": None, "color_transfer": None, **more})

        everything = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"
        self.assertEqual((note(), note(width=1280, height=720), note(color_space="unknown")), (everything,) * 3)
        self.assertEqual(note(color_space="bt709", color_transfer="bt709"), "setparams=color_primaries=bt709")
        for told in ({"color_space": "bt709", "color_primaries": "bt709", "color_transfer": "bt709"}, {"color_space": "smpte170m"}, {"is_hdr": True}, {"width": 480, "height": 640}):
            self.assertEqual(note(**told), "", told)


@unittest.skipUnless(apple_converter_available(), "needs a Mac with swiftc")
class TestAnHdrRecordingKeepsItsColours(RenderCase):
    """The curve of phone HDR (HLG) is made so that a normal screen can show the same numbers: grey stays that grey, skin
    stays that skin. Apple's converter gives exactly this. The usual filters give grey skin and burnt out walls."""

    PERCENT = [(0, 0, 0), (10, 10, 10), (25, 25, 25), (38, 38, 38), (50, 50, 50), (62, 62, 62), (75, 75, 75), (90, 90, 90),
               (58, 46, 40), (45, 58, 50), (60, 20, 20), (20, 55, 25), (22, 24, 60), (70, 62, 30), (30, 45, 55), (100, 100, 100)]
    SIDE = 64

    def patches(self, path: Path) -> np.ndarray:
        side = 4 * self.SIDE
        frame = first_picture(path, (side, side))
        middle = slice(self.SIDE // 4, 3 * self.SIDE // 4)
        return np.array([np.median(frame[r * self.SIDE:(r + 1) * self.SIDE, c * self.SIDE:(c + 1) * self.SIDE][middle, middle].reshape(-1, 3), 0) for r in range(4) for c in range(4)])

    def write_phone_clip(self, path: Path) -> None:
        side = 4 * self.SIDE
        picture = np.zeros((side, side, 3), np.uint16)
        for n, colour in enumerate(self.PERCENT):
            row, col = (v * self.SIDE for v in divmod(n, 4))
            picture[row:row + self.SIDE, col:col + self.SIDE] = [round(v / 100 * 65535) for v in colour]
        voice = path.with_suffix(".wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-", str(voice)], input=made_up.voice(self.SAID, 3.4).tobytes(), check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-s", f"{side}x{side}", "-r", "30", "-i", "-", "-i", str(voice),
                        "-vf", "scale=out_color_matrix=bt2020:out_range=tv,format=p010le", "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", "20M", "-tag:v", "hvc1",
                        "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", "-c:a", "aac", str(path)],
                       input=picture.tobytes() * 102, check=True)

    def test_on_him_and_in_a_scene(self):
        self.write_phone_clip(self.folder / "raw.mov")
        self.prepared(self.plan(width=256, height=256, source={"path": "raw.mov"}, broll=[{"id": "scene", "path": "raw.mov", "speed": 1.0}], captions=[], end_cta=None))
        public, filmed = self.folder / "out" / "reel" / "public", np.array(self.PERCENT) * 2.55
        for made in (public / "spine.mp4", public / "clips" / "scene.mp4"):
            shift = self.patches(made) - filmed
            self.assertLessEqual(np.abs(shift).max(), 4.0, (made.name, shift.round(1).tolist()))


if __name__ == "__main__":
    unittest.main()
