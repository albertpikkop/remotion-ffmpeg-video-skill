"""Tests for the plan check: what would fail after the long render has to be found here, in seconds."""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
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

import end_card
import made_up
import raw_to_reel
from audio_cuts import tighten_pieces_from_waveform
from schema import compute_timeline, validate_plan
from test_engine import _base_plan
from test_headline_panel import CHEST, HIS_FACE, HOLD, base_plan, with_page, words

FRIDAY = {"enabled": True, "mode": "end_card", "style": "dark", "title": "Free tasting on Friday", "url": "Book a table"}


class PlanCase(unittest.TestCase):
    files: Path | None = None

    def errors(self, plan: dict) -> list[str]:
        return validate_plan(plan, self.files or Path("."), check_files=self.files is not None).errors

    def assertRefused(self, plan: dict, *sentences: str) -> None:
        found = self.errors(plan)
        for sentence in sentences:
            self.assertTrue(any(sentence in e for e in found), f"{sentence!r} not in {found}")


class TestOnPaper(PlanCase):
    """What stands in the plan is measured like the finished video, without any file."""

    def setUp(self):
        whole = mock.patch.object(end_card, "LEAST_S", 0.0)  # these small plans have a card of a second; its length has a test of its own
        whole.start()
        self.addCleanup(whole.stop)

    def ad(self, **more) -> dict:
        """An ad with captions, as Meta asks for it."""
        return {"name": "small-ad", "placement": "ad", "overlay_mode": "clean_talking_head", "source": {"path": "raw.mov"},
                "pieces": [{"id": "p1", "start": 0.0, "end": 9.0}], "end_hold_s": 1.0, "caption_y": 1100,
                "shots": [{"t0": 0.0, "t1": 9.0, "kind": "talking"}, HOLD], "captions": [{"t0": 0.0, "t1": 2.0, "text": "Fresh beans every day"}],
                "qa": {"safe_area": {"enabled": True, "top_px": 285, "bottom_px": 672, "left_px": 65, "right_px": 65}}, **more}

    def test_the_plans_of_these_tests_are_fine_themselves(self):
        for plan in (self.ad(), base_plan(), _base_plan()):
            self.assertEqual(self.errors(plan), [])

    def test_a_page_below_the_line_meta_covers_is_refused(self):
        self.assertRefused(with_page(0, box=[65, 1000, 1015, 1500], max_size=170, valign="bottom"), "headline_panel page 0 ('fresh') sits at", "outside x 65-1015, y 285-1248")

    def test_captions_that_reach_under_that_line_are_refused(self):
        self.assertRefused(self.ad(caption_y=1148, caption_scale=1.25, captions=[{"t0": 0.0, "t1": 2.0, "text": "Fresh beans"}]), "captions[0]", "1248")

    def test_a_page_that_runs_into_the_end_card_is_refused(self):
        plan = base_plan()
        plan["end_cta"] = {**FRIDAY, "start_s": 8.4}
        self.assertRefused(plan, "headline_panel.pages[2] stays until 9.000s, but the end card covers it from 8.400s on")
        self.assertEqual(self.errors({**plan, "end_cta": {**FRIDAY, "start_s": 9.0}}), [])

    def test_a_black_gap_before_the_last_card_is_refused(self):
        """The template draws by two numbers: when the card covers everything, and until when the footage is under it."""
        for style, covers in (("light", 276), ("dark", 270)):
            plan = {**base_plan(), "end_cta": {**FRIDAY, "style": style, "start_s": 9.0}}
            self.assertEqual(end_card.timing(plan), {"coversFrame": covers, "footageUntil": covers})
            self.assertEqual(self.errors(plan), [], "his last picture stays under the card until then")
        light = {**base_plan(), "end_cta": {**FRIDAY, "style": "light", "start_s": 9.0}}
        with mock.patch.object(end_card, "footage_until", return_value=270):  # gone with the first picture of the card, as it was once
            self.assertRefused(light, "The video would be black from 9.00s to 9.20s")

    def test_words_that_come_up_when_the_page_is_over_are_refused(self):
        late = words("Good coffee starts with fresh beans", 0.0)
        late[-1]["t"] = 2.97
        self.assertRefused(with_page(0, words=late), "beans comes up less than")

    def test_a_last_picture_that_stands_still_is_refused(self):
        plan = base_plan()
        plan["shots"][-1] = {"t0": 9.0, "t1": 10.0, "kind": "end_hold"}
        self.assertRefused(plan, "The video stands still for 1.0s at its end")
        self.assertEqual(self.errors({**plan, "end_cta": {**FRIDAY, "start_s": 9.0}}), [], "the card moves")

    def test_captions_nobody_could_read_are_refused(self):
        self.assertRefused(self.ad(captions=[{"t0": 0.0, "t1": 0.08, "text": "Fresh beans"}]), "is never whole on the picture")
        self.assertRefused(self.ad(captions=[{"t0": 0.0, "t1": 2.0, "text": "Fresh \u8c46"}]), "has no '\u8c46'")
        self.assertRefused(self.ad(theme={"captionColor": "cream"}), "theme.captionColor")

    def test_a_card_out_of_the_safe_area_or_in_unreadable_colours_is_refused(self):
        card = {**FRIDAY, "start_s": 9.0}
        self.assertRefused({**base_plan(), "end_cta": {**card, "title": "Free tasting on Friday for everybody who writes to us before noon", "title_size": 160}}, "end_cta")
        self.assertRefused({**base_plan(), "end_cta": {**card, "text_color": "#1A1C20"}}, "cannot be read on")
        self.assertRefused({**base_plan(), "end_cta": {**card, "style": "drak"}}, "end_cta.style='drak' invalid")

    def test_settings_the_final_check_would_stumble_over_are_refused(self):
        for asked, sentence in (({"language": "english"}, "language"), ({"preview_picks": [[1.0]]}, "preview_picks"), ({"preview_picks": [[99.0, "End"]]}, "after the end of the video"),
                                ({"min_cut_gap_ms": "short"}, "min_cut_gap_ms")):
            self.assertRefused(self.ad(qa={**self.ad()["qa"], **asked}), sentence)
        self.assertRefused(self.ad(qa=["strict"]), "qa")

    def test_the_answer_says_that_it_was_on_paper_only(self):
        found = validate_plan(self.ad(), Path("."), check_files=False)
        self.assertTrue(any("on paper only" in w for w in found.warnings))
        self.assertFalse(found.summary["checked_with_files"])

    def test_a_panel_without_shots_or_without_his_face_gets_a_clear_answer(self):
        for shots in (None, []):
            plan = {**base_plan(), "shots": shots}
            if shots is None:
                del plan["shots"]
            self.assertRefused(plan, "'shots' must be a non-empty list")
        plan = base_plan()
        del plan["headline_panel"]["face_box"]
        self.assertRefused(plan, "face_box")
        self.assertRefused(with_page(0, box=[HIS_FACE[0], HIS_FACE[1] + 100, 1015, HIS_FACE[3]]), "pages[0] writes over his face")

    def test_a_last_card_that_is_gone_too_soon_is_refused_in_an_ad(self):
        with mock.patch.object(end_card, "LEAST_S", 4.0):
            for hold, refused in ((3.7, True), (4.0, False)):
                plan = self.ad(end_hold_s=hold, shots=[{"t0": 0.0, "t1": 9.0, "kind": "talking"}, {**HOLD, "t0": 9.0, "t1": 9.0 + hold}], end_cta={**FRIDAY, "start_s": 9.0})
                self.assertEqual(any("last card stands for 3.7s" in e for e in self.errors(plan)), refused)

    def test_letters_the_font_does_not_have_are_refused(self):
        self.assertRefused(with_page(0, words=words("Good \u0915\u0949\u092b\u0940 today", 0.1)), "the font has no")
        self.assertRefused(self.ad(end_cta={**FRIDAY, "start_s": 9.0, "sub": "\u0915\u0949\u092b\u0940"}), "end_cta.sub")

    def test_the_dark_box_behind_captions_is_refused_with_the_reason(self):
        for asked in ("pill", " Pill "):
            self.assertRefused(self.ad(caption_style=asked), "caption_style 'pill' laid a dark box over the picture and is gone; use 'clean_text'")
        self.assertEqual(self.errors(self.ad(caption_style="clean_text")), [])
        self.assertRefused(self.ad(caption_style="shiny"), "caption_style='shiny' invalid")


class TestPiecesKeepTheirOwnNames(unittest.TestCase):
    def test_a_split_piece_never_takes_the_name_of_another_one(self):
        loud = np.full(900, -60.0, np.float32)
        for start, end in ((20, 100), (200, 280), (420, 500), (620, 700)):
            loud[start:end] = -15.0
        pieces = [{"id": "p1", "start": 0.0, "end": 3.0}, {"id": "p1_a", "start": 4.0, "end": 5.2}, {"id": "p1_c", "start": 6.0, "end": 7.2}]
        made, report = tighten_pieces_from_waveform(pieces, loud, -60.0, 30, {"max_internal_silence_ms": 300})
        names = [p["id"] for p in made]
        self.assertEqual(len(names), 4)
        self.assertEqual(len(set(names)), 4, names)
        self.assertEqual(names[2:], ["p1_a", "p1_c"], "names from the plan stay with their pieces")
        self.assertEqual(report[0]["sub_pieces"], names[:2])


class TestWithTheFiles(PlanCase):
    """A small recording: two sentences, a long pause between them, and four clips."""

    SAID = [(0.3, 1.0), (1.12, 1.9), (2.05, 2.9), (4.1, 4.9), (5.02, 5.8), (5.95, 6.9)]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.files = Path(cls.tmp.name)
        made_up.write_recording(cls.files / "raw.mp4", cls.SAID, 8.0)
        made_up.write_clip(cls.files / "silent.mp4", "testsrc2", 8.0)
        for name, picture, seconds in (("long", "testsrc2", 5.0), ("short", "testsrc2", 1.0), ("still", "color=c=0xC4CCBE", 5.0), ("black", "color=c=black", 5.0)):
            made_up.write_clip(cls.files / f"{name}.mp4", picture, seconds)

    def plan(self, clip: str = "long", **more) -> dict:
        """Two pieces, 5.9 s and one second of quiet, with a scene from 1.0 to 3.0 s."""
        return {"name": "small-reel", "source": {"path": "raw.mp4"}, "pieces": [{"id": "p1", "start": 0.2, "end": 3.05}, {"id": "p2", "start": 4.0, "end": 7.05}],
                "end_hold_s": 1.0, "broll": [{"id": "scene", "path": f"{clip}.mp4", "speed": 1.0}],
                "shots": [{"t0": 0.0, "t1": 1.0, "kind": "talking"}, {"t0": 1.0, "t1": 3.0, "kind": "broll_full", "clip": "scene", "faceBox": "none"},
                          {"t0": 3.0, "t1": 5.9, "kind": "talking"}, {"t0": 5.9, "t1": 6.9, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.03}],
                "captions": [{"t0": 0.1, "t1": 2.7, "text": "Fresh beans every day"}], **more}

    def panel(self, clip: str = "long", **more) -> dict:
        page = {"kind": "phrase", "t0": 0.0, "t1": 5.8, "box": CHEST, "words": words("Good coffee starts with fresh beans", 0.1)}
        return {**self.plan(clip), "captions": [], "headline_panel": {"enabled": True, "face_box": HIS_FACE, "pages": [page]}, **more}

    def test_a_good_plan_passes_with_everything_it_points_to(self):
        for plan in (self.plan(), self.panel()):
            found = validate_plan(plan, self.files)
            self.assertEqual(found.errors, [])
            self.assertTrue(found.summary["checked_with_files"])

    def picture_errors(self, plan: dict) -> list[str]:
        """The same check without making the sound, which takes the longest and is not the question here."""
        import rehearsal

        with mock.patch.object(rehearsal, "_sound_errors", return_value=[]):
            return self.errors(plan)

    def test_a_clip_shorter_than_its_place_is_named(self):
        for plan in (self.plan("short"), self.panel("short")):
            self.assertRefused(plan, "broll 'scene' is too short for shots[1]: it lasts 1.00s")
        slowed = self.plan("short")
        slowed["broll"][0]["speed"] = 0.5
        self.assertEqual(self.picture_errors(slowed), [], "at half speed it is long enough")

    def test_a_scene_that_is_black_or_stands_still_is_named(self):
        self.assertTrue(any("broll 'scene' is black" in e for e in self.picture_errors(self.plan("black"))))
        self.assertTrue(any("broll 'scene' stands still for" in e for e in self.picture_errors(self.panel("still"))))
        moved = self.panel("still")
        moved["shots"][1].update(zoomFrom=1.0, zoomTo=1.05)
        self.assertEqual(self.picture_errors(moved), [])

    def test_a_scene_that_begins_with_a_flash_is_named_before_the_render(self):
        light = [made_up.wall(270, 480, (150, 150, 150))] + [made_up.wall(270, 480, (112, 112 + n % 2, 112)) for n in range(120)]
        made_up.write_video(self.files / "flash.mp4", light, 30)
        found = self.picture_errors(self.plan("flash"))
        self.assertTrue(any("scene 'scene': its first picture is much lighter" in e and "start_s 0.07" in e and "clip_from" in e for e in found), found)
        later = self.plan("flash")
        later["broll"][0]["start_s"] = 0.07
        self.assertFalse([e for e in self.picture_errors(later) if "first picture" in e])

    def test_a_clip_slowed_until_it_judders_is_a_warning(self):
        import rehearsal

        for speed, said in ((0.75, True), (1.0, False)):
            plan = self.plan()
            plan["broll"][0]["speed"] = speed
            with mock.patch.object(rehearsal, "_sound_errors", return_value=[]):
                found = validate_plan(plan, self.files)
            self.assertEqual((found.errors, any("judders" in w for w in found.warnings)), ([], said), found)

    def test_the_sound_is_made_and_measured(self):
        for pieces, sentence in (((0.2, 3.5), (3.7, 7.05)), "is quiet for"), (((0.2, 2.6), (4.3, 7.05)), "cuts into his voice"):
            plan = self.plan(pieces=[{"id": f"p{n}", "start": a, "end": b} for n, (a, b) in enumerate(pieces)])
            end = compute_timeline(plan)["total_seconds"]
            plan["shots"] = [{"t0": 0.0, "t1": end, "kind": "talking", "scaleFrom": 1.0, "scaleTo": 1.05}]
            self.assertRefused(plan, sentence)

    def test_loudness_and_the_end_are_measured_too(self):
        quiet = self.plan()
        quiet["source"] = {"path": "raw.mp4", "audio_polish": {"target_lufs": -20}}
        self.assertRefused(quiet, "It has to be between -16 and -12.5 LUFS")
        self.assertRefused(self.plan(qa={"min_end_hold_s": 2.0}), "The end does not fit")

    def test_a_recording_that_is_too_short_or_silent_is_named(self):
        long = self.plan()
        long["pieces"][1]["end"] = 8.6
        self.assertRefused(long, "pieces[1] ends at 8.600s, but the recording is only 8.000s long")
        self.assertRefused(self.plan(source={"path": "silent.mp4"}), "silent.mp4 has no sound")

    def with_a_pause(self, **more) -> dict:
        """One piece with a long pause in it (2.9 to 4.1 s of the recording), which is taken out."""
        return {**self.plan(pieces=[{"id": "p1", "start": 0.2, "end": 7.05}]), "source": {"path": "raw.mp4", "pause_tightening": {"enabled": True}},
                "shots": [{"t0": 0.0, "t1": 6.85, "kind": "talking"}, {"t0": 6.85, "t1": 7.85, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.03}], **more}

    def test_a_caption_that_lies_in_a_pause_that_is_taken_out_is_named(self):
        self.assertRefused(self.with_a_pause(captions=[{"t0": 3.0, "t1": 3.6, "text": "Fresh beans"}]), "lies in a pause that is taken out")

    def test_it_is_noticed_too_when_the_same_words_come_twice(self):
        said, lost = {"t0": 0.1, "t1": 1.2}, {"t0": 3.0, "t1": 3.6}
        self.assertRefused(self.with_a_pause(captions=[{**said, "text": "Fresh beans"}, {**lost, "text": "Fresh beans"}]), "captions[1] ('Fresh beans') lies in a pause")
        self.assertRefused(self.with_a_pause(captions=[], fact_cards=[{**said, "headline": "Fresh beans", "top": 300}, {**lost, "headline": "Fresh beans", "top": 300}]),
                           "fact_cards[1] ('Fresh beans') lies in a pause")


class TestTheCommandLine(unittest.TestCase):
    SAMPLE = ENGINE_DIR / "examples" / "sample-reel-plan.json"

    def check(self, folder: Path, lacks: str = "", version: tuple = (), still_screen: bool = False, on_paper: bool = True, **more: str) -> subprocess.CompletedProcess:
        """The plan check in a Python that lacks something. The configured other Python only writes down how it was called."""
        other = folder / "other-python"
        other.write_text('#!/bin/sh\necho "other python: $@"\n', encoding="utf-8")
        other.chmod(0o755)
        plan = {**json.loads(self.SAMPLE.read_text(encoding="utf-8")), "still_screen": {"enabled": still_screen, "empty_at": 1.0, "text": [0, 0, 100, 100]}}
        (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        start = (f"import runpy, sys; sys.modules.update(dict.fromkeys({lacks.split()!r})); sys.version_info = {version!r} or sys.version_info; "
                 "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        kept = {k: v for k, v in os.environ.items() if k != "_RAW_TO_REEL_REEXEC"}
        return subprocess.run([sys.executable, "-c", start, str(ENGINE_DIR / "raw_to_reel.py"), "validate-plan", "--plan", str(folder / "plan.json"),
                               *(["--skip-file-check"] if on_paper else [])], capture_output=True, text=True, env={**kept, "RAW_TO_REEL_PYTHON": str(other), **more})

    CANNOT = {  # what this Python lacks, and how it is called in the answer
        "numpy": {"lacks": "numpy"},
        "Python 3.10": {"version": (3, 9, 6)},
        "OpenCV (opencv-python-headless)": {"lacks": "cv2", "still_screen": True, "on_paper": False},
    }

    def test_a_python_that_cannot_do_it_hands_over_to_the_right_one_and_says_so(self):
        for name, case in self.CANNOT.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                done = self.check(Path(td), **case)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("other python:", done.stdout)
                self.assertIn("validate-plan --plan", done.stdout)
                self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
                self.assertIn(name, done.stderr)
                self.assertIn(str(Path(td) / "other-python"), done.stderr)

    def test_without_any_right_python_one_sentence_names_what_is_missing(self):
        for name, case in self.CANNOT.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                done = self.check(Path(td), **case, _RAW_TO_REEL_REEXEC="1")
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn(name, done.stderr.partition("validate-plan needs ")[2].partition(", which ")[0], done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_opencv_is_asked_for_only_where_it_is_used(self):
        for case in ({"still_screen": False}, {"still_screen": True}):  # on paper nothing is taken out of a picture
            with tempfile.TemporaryDirectory() as td:
                self.assertNotIn("OpenCV", self.check(Path(td), lacks="cv2", **case).stderr)

    def test_a_render_that_could_not_be_checked_does_not_start(self):
        """No Whisper model on this disk: the video could never pass, so nobody waits for it."""
        import checked
        import qa
        import schema
        import spine

        with tempfile.TemporaryDirectory() as td, mock.patch.object(qa, "whisper_problem", return_value="no model here"), \
                mock.patch.object(checked, "check", return_value=schema.ValidationResult(ok=True)), \
                mock.patch.object(spine, "build_and_render", side_effect=AssertionError("it was rendered")), contextlib.redirect_stderr(io.StringIO()) as said:
            asked = argparse.Namespace(plan=str(self.SAMPLE), out=td, assets_dir=None, freeze_dir=None, concurrency=1, crf=18)
            self.assertEqual(raw_to_reel.cmd_render(asked), 2)
        self.assertIn("no model here", said.getvalue())


class TestThePlanStaysAsItWas(PlanCase):
    def test_checking_changes_nothing_in_it(self):
        for plan in (base_plan(), _base_plan()):
            before = copy.deepcopy(plan)
            self.errors(plan)
            self.assertEqual(plan, before)


if __name__ == "__main__":
    unittest.main()
