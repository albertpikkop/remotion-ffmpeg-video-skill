"""Tests for the checks of the finished video: each one has to see what it judges, and to fail when it cannot."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(ENGINE_DIR / "tests"))

import made_up
import qa
from qa import evaluate_caption_opacity, evaluate_safe_area
from test_headline_panel import HIS_FACE, base_plan, with_page, words

W, H, FPS, TOP = 720, 480, 30, 200
FRAMES = 15


class InAFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class TestCaptionsAreReallyLookedFor(InAFolder):
    TEXT = "Fresh beans today"

    def plan(self, **more) -> dict:
        return {"fps": FPS, "width": W, "height": H, "caption_y": TOP, "captions": [{"t0": 0.0, "t1": 0.5, "text": self.TEXT}],
                "theme": {"captionColor": "#FAF1E4", "highlight": "#E78B2F"}, **more}

    def judged(self, pictures: list[np.ndarray], **more) -> dict:
        video = made_up.write_video(self.folder / "finished.mp4", pictures, FPS)
        return evaluate_caption_opacity(video, self.plan(**more), width=W, height=H)

    def said(self, text: str = TEXT, strength: float = 1.0, wall: tuple[int, int, int] = made_up.WALL) -> np.ndarray:
        return made_up.with_caption(made_up.wall(W, H, wall), text, TOP, strength=strength)

    def test_a_caption_that_is_there_passes(self):
        for wall in (made_up.WALL, (24, 24, 24), (250, 250, 250)):
            found = self.judged([self.said(strength=0.6)] * 3 + [self.said(wall=wall)] * (FRAMES - 3))
            self.assertTrue(found["passed"], found)
            self.assertEqual((found["captions_checked"], found["dim_frames_count"]), (1, 0))

    def test_a_missing_caption_is_a_failure_however_bright_the_picture_is(self):
        lamp = made_up.wall(W, H)
        lamp[TOP:TOP + 80, 200:520] = (255, 252, 240)
        for name, picture in {"a light wall": made_up.wall(W, H), "a lamp in its place": lamp, "a dark room": made_up.wall(W, H, (20, 20, 22))}.items():
            found = self.judged([picture] * FRAMES)
            self.assertFalse(found["passed"], (name, found))

    def test_a_caption_that_goes_faint_for_one_picture_is_a_failure(self):
        pictures = [self.said()] * FRAMES
        pictures[7] = self.said(strength=0.45)
        found = self.judged(pictures)
        self.assertFalse(found["passed"], found)
        self.assertEqual([f["frame"] for f in found["dim_frames"]], [7])

    def test_other_words_or_a_missing_word_are_not_this_caption(self):
        for wrong in ("Fresh milk today!", "Fresh beans"):
            self.assertFalse(self.judged([self.said(wrong)] * FRAMES)["passed"], wrong)

    def test_a_caption_nobody_can_look_at_never_passes(self):
        self.assertFalse(self.judged([self.said()] * 8)["passed"], "the video stops in the middle of the caption")
        hidden = {"end_cta": {"enabled": True, "mode": "end_card", "start_s": 0.0, "title": "Free tasting"}}
        self.assertFalse(self.judged([self.said()] * FRAMES, **hidden)["passed"], "the end card stands over it all the time")
        broken = self.folder / "broken.mp4"
        broken.write_bytes(b"no video")
        with self.assertRaises(RuntimeError):
            evaluate_caption_opacity(broken, self.plan(), width=W, height=H)

    def test_a_video_without_captions_has_nothing_to_check(self):
        found = self.judged([made_up.wall(W, H)] * 3, captions=[])
        self.assertEqual((found["enabled"], found["passed"]), (False, True))


class TestOneWrongFrame(InAFolder):
    def looked(self, light: list[int], expected: int | None = None) -> dict:
        import frame_check

        pictures = [made_up.wall(96, 160, (v, v, v)) for v in light]
        return frame_check.look(made_up.write_video(self.folder / "finished.mp4", pictures, FPS), FPS, expected)

    def test_one_dark_frame_between_bright_ones_fails(self):
        for at in (0, 10, 19):  # also the very first and the very last one: nothing comes before and after them
            light = [180] * 20
            light[at] = 0
            found = self.looked(light)
            self.assertFalse(found["passed"], at)
            self.assertEqual([d["frame"] for d in found["dark"]], [at])
        self.assertFalse(self.looked([180] * 9 + [70, 60] + [180] * 9)["passed"], "two dark frames, and not quite black")

    def test_cuts_fades_and_dark_scenes_are_no_wrong_frames(self):
        for name, light in {"even": [180] * 20, "a cut to a night scene": [180] * 10 + [30] * 10, "a dark scene": [180] * 5 + [30] * 10 + [180] * 5,
                            "a fade out": list(range(200, 0, -10)), "a fade in": list(range(10, 210, 10)), "a fast fade": [200, 200, 160, 120, 80, 40, 10],
                            "a night": [4, 3, 4, 2, 4, 3, 4, 4]}.items():
            self.assertTrue(self.looked(light)["passed"], name)

    def test_what_cannot_be_seen_never_passes(self):
        import frame_check

        self.assertFalse(frame_check.look(self.folder / "nowhere.mp4", FPS)["passed"])
        self.assertFalse(self.looked([180, 180])["passed"], "too short to compare")
        self.assertFalse(self.looked([180] * 20, expected=30)["passed"], "ten frames nobody has seen")


class TestHisFaceStaysFree(unittest.TestCase):
    """Large words: every page is measured against his face, also when the plan does not ask for it."""

    def test_a_page_over_his_mouth_is_a_failure(self):
        good = evaluate_safe_area(base_plan())
        self.assertTrue(good["face_clearance"]["enabled"])
        self.assertTrue(good["passed"], good["violations"])
        mouth = [HIS_FACE[0], HIS_FACE[3] - 160, 1015, HIS_FACE[3] + 40]
        found = evaluate_safe_area(with_page(0, box=mouth))
        self.assertFalse(found["face_clearance"]["passed"])
        self.assertFalse(found["passed"])
        self.assertTrue(any("pages[0] writes over his face" in v for v in found["violations"]), found["violations"])

    def test_a_panel_that_does_not_say_where_his_face_is_fails(self):
        plan = base_plan()
        del plan["headline_panel"]["face_box"]
        found = evaluate_safe_area(plan)
        self.assertFalse(found["passed"])
        self.assertTrue(any("face_box is missing" in v for v in found["violations"]), found["violations"])

    def test_a_scene_nobody_has_looked_at_is_a_failure_until_somebody_did(self):
        plan = base_plan()
        plan["broll"] = [{"id": "door", "path": "door.mp4", "speed": 1.0}]
        plan["shots"] = [{"t0": 0.0, "t1": 1.0, "kind": "talking"}, {"t0": 1.0, "t1": 2.0, "kind": "broll_full", "clip": "door"},
                         {"t0": 2.0, "t1": 9.0, "kind": "talking"}, plan["shots"][-1]]
        self.assertFalse(evaluate_safe_area(plan)["passed"])
        self.assertTrue(evaluate_safe_area(plan)["face_clearance"]["not_looked_at"])
        for answer, passes in ({"faceBox": "none"}, True), ({"faceBox": [300, 1000, 700, 1300]}, False), ({"facesSeen": []}, True), \
                              ({"facesSeen": [[40, 300, 1000, 700, 1300]]}, False):
            told = copy.deepcopy(plan)
            told["shots"][1].update(answer)
            self.assertEqual(evaluate_safe_area(told)["passed"], passes, answer)


class TestTheClassicFaceCheck(unittest.TestCase):
    """Captions and lists: the numbers for his face come from the plan. Without them the check has seen nothing."""

    def judged(self, clearance: dict, **more) -> dict:
        plan = {"fps": 30, "width": 1080, "height": 1920, "caption_y": 1255, "captions": [{"t0": 0, "t1": 1, "text": "Fresh beans"}], **more,
                "qa": {"safe_area": {"enabled": True, "top_px": 100, "bottom_px": 380, "right_px": 65, "left_px": 40, "face_clearance": clearance}}}
        return evaluate_safe_area(plan)["face_clearance"]

    def test_it_fails_without_the_numbers_and_passes_with_them(self):
        self.assertFalse(self.judged({"enabled": True})["passed"])
        self.assertTrue(self.judged({"enabled": True, "mouth_y_max_px": 1100})["passed"])
        self.assertFalse(self.judged({"enabled": True, "mouth_y_max_px": 1240})["passed"])

    def test_a_list_over_the_picture_needs_all_three(self):
        points = {"memory_points": {"enabled": True, "layout": "overlay_plain", "top": 200, "items": [{"t0": 0, "text": "Water first"}]}}
        self.assertFalse(self.judged({"enabled": True, "mouth_y_max_px": 1100}, **points)["passed"])
        self.assertTrue(self.judged({"enabled": True, "eyebrow_y_min_px": 700, "mouth_y_min_px": 980, "mouth_y_max_px": 1100}, **points)["passed"])

    def test_with_nothing_to_look_at_it_is_no_check_and_no_pass(self):
        found = self.judged({"enabled": True, "mouth_y_max_px": 1100}, captions=[])
        self.assertEqual((found["enabled"], found["passed"]), (False, None))


class TestFacesInTheFootage(unittest.TestCase):
    """The footage itself is looked at. Here somebody else does the looking, so that it runs on every machine."""

    def looked(self, plan: dict, seen: list[list[float]], **more):
        import faces

        with mock.patch.object(faces, "find", side_effect=lambda pictures: [seen] * len(pictures)):
            return faces.look(plan, lambda shot, frame, path: None, **more)

    def test_a_box_that_is_not_where_his_face_is_seen_is_an_error(self):
        right = [v / 2 for v in HIS_FACE]  # the pictures looked at are half as wide
        self.assertEqual(self.looked(base_plan(), [right]).errors, [])
        found = self.looked(base_plan(), [[60, 700, 220, 900]]).errors
        self.assertTrue(found and "it is seen at [120, 1400, 440, 1800]" in found[0], found)

    def test_a_scene_without_an_answer_gets_what_was_seen_in_it(self):
        import headline_panel

        plan = base_plan()
        plan["shots"] = [{"t0": 0.0, "t1": 3.0, "kind": "broll_full", "clip": "door"}, {"t0": 3.0, "t1": 9.0, "kind": "talking"}, plan["shots"][-1]]
        self.assertEqual(headline_panel.unseen_scenes(plan), [0])
        nobody, somebody, tiny = ([], [[100, 480, 400, 700]], [[100, 520, 130, 560]])
        for seen, clear in ((nobody, True), (somebody, False), (tiny, True)):
            told = self.looked(plan, seen, check_boxes=False).plan
            self.assertEqual(headline_panel.unseen_scenes(told), [])
            self.assertEqual(headline_panel.face_errors(told) == [], clear, seen)
        self.assertNotIn("facesSeen", str(plan), "the plan itself stays as it was")


class TestTheLastCardIsMeasured(unittest.TestCase):
    SAFE = {"enabled": True, "top_px": 285, "bottom_px": 672, "left_px": 65, "right_px": 65}

    def judged(self, **card) -> dict:
        plan = {"fps": 30, "width": 1080, "height": 1920, "captions": [], "qa": {"safe_area": self.SAFE},
                "end_cta": {"mode": "end_card", "style": "dark", "start_s": 5.0, "title": "Free tasting on Friday", "url": "Book a table", **card}}
        return evaluate_safe_area(plan)

    def test_a_card_that_fits_passes_and_its_edges_are_in_the_report(self):
        found = self.judged()
        self.assertTrue(found["passed"], found["violations"])
        edges = found["end_cta_bounds"]
        self.assertTrue(edges["x0"] >= 65 and edges["x1"] <= 1015 and 285 <= edges["y0"] < edges["y1"] <= 1248, edges)

    def test_a_card_that_runs_out_of_the_safe_area_fails(self):
        long = "Free tasting on Friday with every roast we have, and a seat at the bar for everybody who writes to us before noon"
        for name, found in {"dark": self.judged(title=long, title_size=150), "light": self.judged(title=f"{long}. {long}. {long}", style="light"),
                            "strip": self.judged(mode="lower_pill", style="light", top=1230),
                            "wide word": self.judged(title="Extraordinarilyfresh", title_size=160)}.items():
            self.assertFalse(found["passed"], name)
            self.assertTrue(any(v.startswith("end_cta") for v in found["violations"]), (name, found["violations"]))

    def test_it_is_looked_for_in_the_finished_video(self):
        import end_card

        plan = {"fps": 30, "width": 1080, "height": 1920, "end_cta": {"mode": "end_card", "style": "dark", "start_s": 0.0, "title": "Free tasting", "url": "Book now"}}
        parts, night = end_card.parts_of(plan, 1255), made_up.wall(1080, 1920, (14, 16, 20))

        def drawn(names: set[str]) -> np.ndarray:
            picture = night.copy()
            for part in parts:
                rows, cols = slice(int(part.y0), int(part.y1)), slice(int(part.x0), int(part.x1))
                stripes = np.zeros_like(picture[rows, cols])
                stripes[:, ::6] = stripes[:, 1::6] = stripes[:, 2::6] = 240  # something with edges, as letters have
                inside = np.full_like(stripes, (231, 139, 47)) if part.field else stripes
                picture[rows, cols] = inside if part.name in names else picture[rows, cols]
            return picture

        everything = {part.name for part in parts}
        with tempfile.TemporaryDirectory() as td:
            def look(picture: np.ndarray) -> dict:
                return end_card.look(made_up.write_video(Path(td) / "card.mp4", [picture] * 3), plan, 1255, 1)

            self.assertTrue(look(drawn(everything))["passed"])
            for missing in ("title", "url", "arrow"):
                found = look(drawn(everything - {missing}))
                self.assertFalse(found["passed"])
                self.assertTrue(any(missing in v for v in found["violations"]), (missing, found))
            stray = drawn(everything)
            stray[1500:1560, 200:500:4] = 240
            self.assertFalse(look(stray)["passed"], "something stands where nobody worked it out")
            self.assertFalse(end_card.look(Path(td) / "nowhere.mp4", plan, 1255, 1)["passed"])

    def test_a_card_that_is_black_or_empty_for_a_while_is_found(self):
        import end_card

        plan = {"width": 720, "height": 1280, "fps": 10, "end_cta": {"mode": "end_card", "style": "dark", "start_s": 0.5, "title": "Free tasting", "url": "Book now", "bg_color": "#0A1C14"}}
        empty = np.full((1280, 720, 3), (10, 28, 20), np.uint8)
        card = empty.copy()
        for part in end_card.parts_of(plan, 1255):
            rows, cols = slice(int(part.y0), int(part.y1)), slice(int(part.x0), int(part.x1))
            card[rows, cols] = np.where((np.arange(cols.stop - cols.start) // 4 % 2)[None, :, None] == 0, (250, 241, 228), (10, 28, 20))
        black, before = np.zeros_like(card), np.full_like(card, 120)
        film = [before] * 5 + [empty] * 2 + [card] * 23
        cases = {"good": (film, True), "black in the middle": (film[:12] + [black] * 8 + film[20:], False), "one black frame between two looks": (film[:16] + [black] + film[17:], False),
                 "black while it comes up": (film[:5] + [black] * 2 + film[7:], False), "empty for a second": (film[:12] + [empty] * 10 + film[22:], False)}
        for name, (pictures, passes) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                found = end_card.look_through(made_up.write_video(Path(td) / "card.mp4", pictures, 10), plan, 1255, len(pictures))
                self.assertEqual(found["passed"], passes, found)

    def test_a_light_card_may_be_further_from_its_colour_than_a_dark_one(self):
        """The template paints the light card as a gradient through its colour, so its middle value is up to 15 away."""
        import end_card

        def passes(style: str, ground: tuple[int, int, int], ink: tuple[int, int, int], off: int, over: int | None = None) -> bool:
            plan = {"width": 720, "height": 1280, "fps": 10, "end_cta": {"mode": "end_card", "style": style, "start_s": 0.5, "title": "Free tasting", "url": "Book now",
                                                                         "bg_color": "#%02X%02X%02X" % ground, "text_color": "#%02X%02X%02X" % ink}}
            drawn = tuple(v + off for v in ground)
            card = np.full((1280, 720, 3), drawn, np.uint8)
            for part in end_card.parts_of(plan, 1255):
                rows, cols = slice(int(part.y0), int(part.y1)), slice(int(part.x0), int(part.x1))
                card[rows, cols] = np.where((np.arange(cols.stop - cols.start) // 4 % 2)[None, :, None] == 0, ink, drawn)
            film = [np.full_like(card, 120)] * 5 + [card] * 25
            film = film if over is None else film[:15] + [np.full_like(card, over)] * 3 + film[18:]
            with tempfile.TemporaryDirectory() as td:
                return end_card.look_through(made_up.write_video(Path(td) / "card.mp4", film, 10), plan, 1255, len(film))["passed"]

        light, dark = ("light", (207, 227, 235), (16, 32, 64)), ("dark", (10, 28, 20), (250, 241, 228))
        self.assertTrue(passes(*light, off=16))
        self.assertTrue(passes(*dark, off=0))
        self.assertFalse(passes(*dark, off=16), "the dark card keeps its narrow limit")
        self.assertFalse(passes(*light, off=0, over=0), "black for a while")
        self.assertFalse(passes(*light, off=0, over=150), "covered for a while")

    def test_colours_nobody_can_read_are_refused(self):
        import end_card

        for colours, wrong in (({}, False), ({"text_color": "#20242A"}, True), ({"accent_color": "#181818"}, True), ({"bg_color": "dark blue"}, True)):
            plan = {"end_cta": {"mode": "end_card", "style": "dark", "start_s": 1.0, "title": "Free tasting", "url": "Book now", **colours}}
            self.assertEqual(bool(end_card.colour_errors(plan)), wrong, colours)


class TestTheWholeFinalCheck(InAFolder):
    """The complete check on a small finished video. Only Whisper is played by somebody else, who knows what was said."""

    SPOKEN = [(0.10, 0.75, "Fresh"), (0.90, 1.70, "beans")]
    SECONDS = 2.4

    def plan(self) -> dict:
        return {"name": "small", "fps": FPS, "width": W, "height": H, "caption_y": TOP, "theme": {"captionColor": "#FAF1E4"},
                "captions": [{"t0": 0.0, "t1": 1.8, "text": "Fresh beans"}], "shots": [{"t0": 0.0, "t1": self.SECONDS, "kind": "talking"}]}

    def finished(self, caption: str = "Fresh beans", dark: tuple[int, ...] = (), stands: range = range(0), light: tuple[int, ...] = ()) -> Path:
        import sound

        bare = made_up.wall(W, H)
        said, pictures = made_up.with_caption(bare, caption, TOP) if caption else bare, []
        for n in range(round(self.SECONDS * FPS)):
            picture = (said if n < 1.8 * FPS else bare).copy()
            picture[H - 60:, (n * 9) % (W - 80):(n * 9) % (W - 80) + 80] = (120, 60, 40)  # something always moves
            picture = pictures[-1] if n in stands and pictures else picture
            picture = np.clip(picture.astype(np.int16) + 30, 0, 255).astype(np.uint8) if n in light else picture
            pictures.append(np.zeros_like(picture) if n in dark else picture)
        video = made_up.write_video(self.folder / "picture.mp4", pictures, FPS)
        quiet, loud, out = (self.folder / name for name in ("voice.wav", "loud.wav", "finished.mp4"))
        heard = made_up.voice([(a, b) for a, b, _ in self.SPOKEN], self.SECONDS)
        for gain, wav in ((1.0, quiet), (None, loud)):
            gain = gain or 10 ** ((-14.0 - sound.loudness(quiet)[0]) / 20)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", "-", str(wav)], input=(heard * gain).astype(np.float32).tobytes(), check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(loud), "-c:v", "copy", *sound.PACKED, "-movflags", "+faststart", str(out)], check=True)
        return out

    def report(self, video: Path, **more) -> dict:
        words = [types.SimpleNamespace(start=a, end=b, word=w) for a, b, w in self.SPOKEN]
        listener = types.SimpleNamespace(transcribe=lambda *_, **__: ([types.SimpleNamespace(start=0.1, end=1.7, text="Fresh beans", words=words)], None))
        timeline = self.folder / "timeline_map.json"
        timeline.write_text(json.dumps({"pieces": [], "cut_times_s": []}), encoding="utf-8")
        with mock.patch.object(qa, "load_whisper_model", return_value=listener):
            return qa.run_qa(video, timeline, {**self.plan(), **more}, self.folder / "out", self.folder / "frozen")

    def failed(self, report: dict) -> list[str]:
        return sorted(name for name, result in report["checks"].items() if result != "PASS")

    def test_a_good_video_passes_and_is_kept(self):
        report = self.report(self.finished())
        self.assertEqual((self.failed(report), report["status"]), ([], "PASS"))
        self.assertTrue(Path(report["frozen_mp4"]).is_file())

    def test_one_black_frame_stops_it(self):
        report = self.report(self.finished(dark=(60,)))
        self.assertEqual((self.failed(report), report["status"], report["frozen_mp4"]), (["single_dark_frames_zero"], "FAIL", None))
        self.assertEqual(report["single_dark_frames"]["dark"][0]["frame"], 60)

    def test_a_picture_that_freezes_stops_it(self):
        self.assertEqual(self.failed(self.report(self.finished(stands=range(20, 45)))), ["freezedetect_zero"])

    def test_only_a_full_last_card_may_stand_still(self):
        said = "lavfi.freezedetect.freeze_start: 4.2\nlavfi.freezedetect.freeze_end: 6\nlavfi.freezedetect.freeze_start: 9.4"
        card = {"enabled": True, "mode": "end_card", "style": "dark", "start_s": 9.0, "title": "Free tasting"}
        self.assertEqual(qa._frozen_before_the_card(said, {"end_cta": card}), ["freeze_start: 4.2"])
        self.assertEqual(len(qa._frozen_before_the_card(said, {"end_cta": {**card, "mode": "lower_pill"}})), 2)

    def test_a_cut_that_begins_with_a_flash_stops_it(self):
        two = [{"t0": 0.0, "t1": 1.0, "kind": "talking"}, {"t0": 1.0, "t1": self.SECONDS, "kind": "talking"}]
        report = self.report(self.finished(light=(30,)), shots=two)
        self.assertEqual((self.failed(report), report["single_dark_frames"]["flashes"][0]["frame"]), (["cut_flashes_zero"], 30))
        self.assertEqual(self.failed(self.report(self.finished(), shots=two)), [])

    def test_a_cut_between_two_pictures_is_looked_at_where_the_template_puts_it(self):
        """1.15 s is picture 34.5: the template rounds up. One picture earlier the old scene would be taken for a flash."""
        two = [{"t0": 0.0, "t1": 1.15, "kind": "talking"}, {"t0": 1.15, "t1": self.SECONDS, "kind": "talking"}]
        self.assertEqual(qa._cut_frames({"shots": two}, [1.15], 30), [0, 35])
        report = self.report(self.finished(light=tuple(range(35))), shots=two)
        self.assertEqual((self.failed(report), report["single_dark_frames"]["flashes"]), ([], []))

    def test_a_voice_nobody_wrote_down_is_a_warning_with_its_seconds(self):
        loud = np.full(1000, -60.0, np.float32)
        for start, end in ((50, 200), (300, 640), (700, 820)):
            loud[start:end] = -20.0
        words = [{"s": 0.5, "e": 2.0, "w": "one"}, {"s": 7.0, "e": 8.2, "w": "two"}]
        (start, end), = qa.silent_stretches(loud, -60.0, words)
        self.assertAlmostEqual(start, 3.0, delta=0.1)
        self.assertAlmostEqual(end, 6.4, delta=0.1)
        self.assertEqual(qa.silent_stretches(loud, -60.0, [*words, {"s": 4.0, "e": 5.2, "w": "three"}]), [])

    def test_a_word_stretched_over_his_voice_does_not_count_as_heard(self):
        loud = np.full(1500, -60.0, np.float32)
        loud[50:1270] = -20.0
        words = [{"s": 0.5, "e": 1.0, "w": "one"}, {"s": 1.0, "e": 12.7, "w": "two"}]  # 11.7 s for one word
        (start, end), = qa.silent_stretches(loud, -60.0, words)
        self.assertAlmostEqual(start, 3.0, delta=0.1)
        self.assertAlmostEqual(end, 12.7, delta=0.1)
        self.assertEqual(qa.silent_stretches(loud[:300], -60.0, [words[0], {"s": 1.0, "e": 2.9, "w": "two"}]), [], "a long word is no stretched one")

    def test_a_dark_last_card_is_not_taken_for_black(self):
        hits = ["black_start:1.2 black_end:1.4 black_duration:0.2", "black_start:9.0 black_end:13.5 black_duration:4.5"]
        card = {"enabled": True, "mode": "end_card", "style": "dark", "start_s": 9.0, "title": "Free tasting"}
        self.assertEqual(qa._black_outside_the_card(hits, {"end_cta": card}), hits[:1])
        self.assertEqual(qa._black_outside_the_card(hits, {"end_cta": {**card, "style": "light"}}), hits)

    def test_a_missing_caption_stops_it(self):
        self.assertEqual(self.failed(self.report(self.finished(caption=""))), ["caption_opacity_pass"])

    def test_a_missing_last_card_stops_it(self):
        card = {"enabled": True, "mode": "lower_pill", "start_s": 1.9, "top": 300, "title": "Free tasting", "url": "Book now"}
        report = self.report(self.finished(), end_cta=card)
        self.assertEqual(self.failed(report), ["end_card_words_drawn_pass"])

    def test_words_over_his_mouth_stop_it(self):
        panel = {"enabled": True, "face_box": [100, 60, 500, 400], "pages": [{"kind": "phrase", "t0": 0.0, "t1": 1.8, "box": [80, 200, 640, 420], "words": words("Fresh beans", 0.1)}]}
        report = self.report(self.finished(), headline_panel=panel, captions=[])
        self.assertIn("face_clearance_pass", self.failed(report))


if __name__ == "__main__":
    unittest.main()
