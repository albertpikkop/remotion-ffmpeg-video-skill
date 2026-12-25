"""The final check: a word that is really cut is found, a stretched word of Whisper is not, and the check can be repeated alone."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import checked
import notes
import raw_to_reel
from first_pictures import SceneFlashes
from qa import evaluate_cut_gaps, spread_picks
from schema import ValidationResult

LIMITS = {"floor_db": -48.0, "dur_s": 20.0, "min_cut_gap_ms": 150, "min_end_hold_s": 0.5}


def cut_at_ten(voice_until: float, word_until: float | None) -> dict:
    """The join at 10.0: until when his voice sounds, and until when Whisper says the word lasts."""
    loud = np.full(2000, -48.0, dtype=np.float32)
    loud[940:int(round(voice_until * 100))] = -20.0
    loud[1008:1840] = -20.0
    words = None if word_until is None else [{"s": 9.4, "e": word_until, "w": "roast"}, {"s": 10.08, "e": 10.5, "w": "every"}, {"s": 18.1, "e": 18.4, "w": "day"}]
    return evaluate_cut_gaps([10.0], words, loud, **LIMITS)["cuts"][0]


class ClippedWords(unittest.TestCase):
    def test_a_word_cut_in_the_middle_of_his_voice_is_found(self):
        for word_until in (None, 9.7, 9.99):
            self.assertTrue(cut_at_ten(10.0, word_until)["clipped"], word_until)

    def test_a_word_cut_in_its_last_consonant_is_found_when_whisper_doubts_it(self):
        self.assertTrue(cut_at_ten(9.92, 9.99)["clipped"])

    def test_a_word_whisper_stretched_across_a_real_pause_passes(self):
        """Round 2 of the loop: 373 and 180 ms of quiet, and Whisper let the word last until the next one."""
        for voice_until in (9.63, 9.82, 9.86):
            self.assertFalse(cut_at_ten(voice_until, 9.99)["clipped"], voice_until)


class TheRest(unittest.TestCase):
    def test_a_long_hint_for_the_listener_is_no_file_name(self):
        plan = {"qa": {"whisper_prompt": "fresh coffee every day " * 20}}
        self.assertEqual(len(checked.fingerprint(plan, Path(tempfile.gettempdir()), None)), 64)

    def test_the_sheet_keeps_the_first_and_the_last_picture(self):
        self.assertEqual(spread_picks(list(range(26)), 12)[0::11], [0, 25])
        self.assertEqual(spread_picks([1, 2], 12), [1, 2])

    def again(self, change=None, film: bytes = b"film", timeline: str = "{}", allowed: bool = True, note: str | None = None) -> tuple[int, str, mock.Mock]:
        """check-again after a render of this plan, with what changed since then."""
        with tempfile.TemporaryDirectory() as td:
            out, plan = Path(td), {"name": "ad", "pieces": [], "qa": {"language": "hi"}}
            (out / "ad.mp4").write_bytes(b"film")
            (out / "times.json").write_text("{}")
            made = {"mp4": str(out / "ad.mp4"), "timeline_map": str(out / "times.json")}
            notes.write(out / raw_to_reel.RENDERED_NOTE, {"asked": {"name": "ad", "pieces": []}, "effective_plan": {"name": "ad", "inked": True, "qa": {}}, **made,
                                                          "sha256": {key: notes.fingerprint(Path(place)) for key, place in made.items()}})
            (out / "ad.mp4").write_bytes(film)
            (out / "times.json").write_text(timeline)
            if note is not None:
                (out / raw_to_reel.RENDERED_NOTE).write_text(note)
            (out / "plan.json").write_text(json.dumps({**plan, **(change or {})}))
            args = argparse.Namespace(plan=str(out / "plan.json"), out=td, freeze_dir=None, assets_dir=None)
            said, found = io.StringIO(), ValidationResult(ok=allowed, errors=[] if allowed else ["the pauses are too long"])
            with mock.patch.object(raw_to_reel, "_final_check", return_value=0) as final, mock.patch("checked.check", return_value=found), \
                    mock.patch("schema.load_plan", side_effect=lambda p: json.loads(p.read_text())), contextlib.redirect_stderr(said):
                return raw_to_reel.cmd_check_again(args), said.getvalue(), final

    def test_only_the_check_is_repeated(self):
        code, _, final = self.again({"qa": {"language": "en"}})
        self.assertEqual((code, final.call_args.args[0]), (0, {"name": "ad", "inked": True, "qa": {"language": "en"}}))

    def test_nothing_else_can_be_passed_off_as_that_video(self):
        for change, sentence in (({"film": b"another"}, "ad.mp4 is not what the last render made"), ({"timeline": "[]"}, "times.json is not what"), ({"change": {"name": "other"}}, "Render again"),
                                 ({"allowed": False}, "the pauses are too long"), ({"note": '{"asked'}, "nothing was rendered")):
            with self.subTest(sentence):
                code, said, final = self.again(**change)
                self.assertNotEqual(code, 0)
                self.assertIn(sentence, said)
                final.assert_not_called()

    def test_a_scene_that_flashes_only_after_apples_converter_is_one_line(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "plan.json").write_text("{}")
            for command, more in ((raw_to_reel.cmd_render, {"freeze_dir": None, "concurrency": 1, "crf": 18}), (raw_to_reel.cmd_preview_sheet, {"png": None})):
                said = io.StringIO()
                with mock.patch("spine.build_and_render", side_effect=SceneFlashes("scene 'door' begins with a flash")), mock.patch("checked.check", return_value=ValidationResult(ok=True)), \
                        mock.patch("schema.load_plan", return_value={"name": "ad"}), mock.patch("qa.whisper_problem", return_value=None), contextlib.redirect_stderr(said):
                    self.assertEqual(command(argparse.Namespace(plan=str(Path(td) / "plan.json"), out=td, assets_dir=None, **more)), 1)
                self.assertEqual(said.getvalue(), "ERROR: scene 'door' begins with a flash\n")


class TheGuide(unittest.TestCase):
    def test_his_fixed_rules_stand_near_the_top(self):
        guide = (Path(raw_to_reel.__file__).parent / "SKILL.md").read_text(encoding="utf-8")
        rules = guide[guide.index("## His fixed rules"):guide.index("## The steps")]
        for said in ("face", "logo", "4 seconds", "on the second", "Never join", "owner", "place", "Never loosen a limit to get a PASS", "Colours"):
            self.assertIn(said, rules)


if __name__ == "__main__":
    unittest.main()
