"""The short plan and the lines he says: pure numbers, no footage and no speech to text."""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))

import listening
import schema
import short_plan

HEAD = [300, 200, 780, 900]


def sample() -> dict:
    text = (ENGINE_DIR / "SHORT-PLAN.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))


def built(short: dict, head: list[int] | None = HEAD) -> dict:
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(short_plan, "find_heads", lambda rec, spans, kept: [head] * len(spans)):
        return short_plan.build(short, Path(folder), (1080, 1920), Path(folder) / "heads.json")


class TestWords(unittest.TestCase):
    def test_marks_become_tones_and_lines(self):
        words = short_plan.words_of("One@1 ==two@2 three==@3 / <bad>@4 {good}@5 New_York@6")
        self.assertEqual([w["text"] for w in words], ["One", "two", "three", "bad", "good", "New York"])
        self.assertEqual([w["key"] for w in words], [False, True, True, False, False, False])
        self.assertTrue(words[2]["br"])
        self.assertEqual([w.get("tone") for w in words[3:5]], ["bad", "good"])

    def test_a_word_without_a_second_is_refused(self):
        with self.assertRaisesRegex(short_plan.ShortPlanError, "no second"):
            short_plan.words_of("One@1 two")


class TestBuild(unittest.TestCase):
    def test_the_sample_becomes_a_plan_that_passes(self):
        plan = built(sample())
        self.assertEqual(schema.validate_plan(plan, ENGINE_DIR, check_files=False).errors, [])
        shots = plan["shots"]
        self.assertEqual([a["t1"] for a in shots[:-1]], [b["t0"] for b in shots[1:]])
        self.assertGreaterEqual(shots[-1]["t1"] - shots[-1]["t0"], 4.0)
        self.assertEqual(plan["headline_panel"]["pages"][0]["t0"], 0.0)

    def test_seconds_of_the_recording_become_seconds_of_the_video(self):
        word = built(sample())["headline_panel"]["pages"][2]["words"][0]
        self.assertAlmostEqual(word["t"], (12.40 - 8.95) + (30.70 - 25.41) + (84.72 - 84.63), delta=0.06)

    def test_what_it_does_not_know_is_refused(self):
        for change in ({"colour": "warm"}, {"lines": []}, {"logo": "one.svg"}, {"lines": [{"from": 5, "to": 4}]},
                       {"lines": [{"from": 1, "to": 4, "show": "late@9"}]}):
            with self.subTest(change), self.assertRaises(short_plan.ShortPlanError):
                built({**sample(), **change})

    def refused(self, sentence: str, **change) -> None:
        with self.assertRaisesRegex(short_plan.ShortPlanError, sentence):
            built({**sample(), **change})

    def page(self, page, **line) -> list[dict]:
        return [{"from": 8.95, "to": 12.40, "show": page, **line}]

    def test_every_thing_in_a_list_has_its_own_tick(self):
        three = {"list": "Beans@9.1 Water@9.5 Milk@10", "show": "all@11 old@11.5"}
        for ticks in ([10.2, 10.6], [10.2, 10.4, 10.6, 10.8], 10.2):
            self.refused("tick", lines=self.page({**three, "ticks": ticks}))
        items = built({**sample(), "scenes": [], "row": [], "lines": self.page({**three, "ticks": [10.2, 10.6, 11]})})["headline_panel"]["pages"][0]["items"]
        self.assertEqual([i["text"] for i in items], ["Beans", "Water", "Milk"])

    def test_words_come_up_in_the_order_they_stand_in(self):
        self.refused("order he says them", lines=self.page("tastes@9.8 coffee@9.3"))
        self.assertEqual(len(short_plan.pages_of({"lines": self.page("Your@8.95 coffee@8.95 / tastes@8.95")})), 1, "the cover: all at once")

    def test_a_last_card_shorter_than_four_seconds_is_refused(self):
        self.refused("at least 4 seconds", card_s=3.7)
        built({**sample(), "card_s": 4.0})

    def test_what_is_written_wrongly_gets_a_sentence_instead_of_a_python_error(self):
        swap = {"to": "CLOSED", "hit_t": 11.2, "land_t": 11.4, "push": [760, -30]}
        for sentence, change in (("without quotation marks", {"lines": [{"from": "8.95", "to": 12.4, "show": "Coffee@9"}]}),
                                 ("without quotation marks", {"card_s": "4.7"}),
                                 ("swap needs land_t", {"lines": self.page({"show": "Shop@9 OPEN@9.4", "swap": {k: v for k, v in swap.items() if k != "land_t"}})}),
                                 ("after hit_t", {"lines": self.page({"show": "Shop@9 OPEN@9.4", "swap": {**swap, "land_t": 11.0}})}),
                                 ("before it begins", {"scenes": [{"clip": "door.mov", "from": 198.0, "to": 194.4}]}),
                                 ("lie over each other", {"scenes": [{"clip": "a.mov", "from": 193.0, "to": 196.0}, {"clip": "b.mov", "from": 195.0, "to": 198.0}]}),
                                 ("the font has no", {"lines": self.page("Good@9 \u0915\u0949\u092b\u0940@9.4")}),
                                 ("card.sub: the font has no", {"card": {"title": "Free tasting", "sub": "\u0915\u0949\u092b\u0940"}}),
                                 ("say it twice", {"lines": [*sample()["lines"], sample()["lines"][0]]}),
                                 ("box goes only with words", {"lines": self.page({"list": "Beans@9.1 Water@9.5", "box": [65, 300, 1015, 560]})})):
            with self.subTest(sentence):
                self.refused(sentence, **change)

    def test_the_two_words_of_a_swap_need_not_be_said(self):
        swap = {"to": "CLOSED", "tone": "bad", "hit_t": 11.2, "land_t": 11.4, "push": [760, -30]}
        page = built({**sample(), "lines": [*self.page({"show": "Your@8.95 shop@8.95 / OPEN@8.95", "swap": swap}), *sample()["lines"][1:]]})["headline_panel"]["pages"][0]
        self.assertEqual((page["swap"]["how"], page["swap"]["to"]), ("knock", "CLOSED"))
        self.assertAlmostEqual(page["swap"]["hit_t"], 11.2 - 8.95, delta=0.03)

    def test_a_low_chin_moves_him_up(self):
        low = [300, 500, 780, 1150]
        plan = built(sample(), low)
        crop = plan["pieces"][0]["crop"]
        self.assertAlmostEqual(crop["w"] / crop["h"], 9 / 16, delta=0.01)
        self.assertLess(short_plan.after_crop(low, crop, (1080, 1920))[3], short_plan.CHIN)

    def test_a_high_chin_changes_nothing(self):
        self.assertNotIn("crop", built(sample())["pieces"][0])


class TestListening(unittest.TestCase):
    INTAKE = {"source": {"duration_s": 12.0},
              "speech_islands": [{"s": 1.0, "e": 2.0}, {"s": 2.2, "e": 3.0}, {"s": 5.0, "e": 7.0}, {"s": 7.5, "e": 9.0}],
              "words": [{"s": s, "e": s + 0.3, "w": w} for s, w in ((1.0, "good"), (1.6, "coffee"), (2.3, "today"), (5.0, "good"), (5.6, "coffee"), (6.4, "today"), (7.6, "bye"))]}

    def test_stretches_have_safe_edges_words_and_twins(self):
        first, second, third = listening.stretches(self.INTAKE)
        self.assertEqual((first["from"], first["to"]), (0.93, 3.3))
        self.assertEqual([w["w"] for w in first["words"]], ["good", "coffee", "today"])
        self.assertEqual((first["again"], second["again"], third["again"]), (None, 1, None))
        self.assertLessEqual(second["to"], 7.5)
        self.assertIn("coffee@5.60", listening.as_text([first, second, third]))

    def test_a_word_after_a_pause_begins_with_his_voice(self):
        loud = [-20.0] * 20 + [-60.0] * 20 + [-20.0] * 30
        words = [{"s": 0.0, "e": 0.2, "w": "one"}, {"s": 0.2, "e": 0.7, "w": "two"}]
        self.assertEqual([w["s"] for w in listening.on_his_voice(words, loud, -40)], [0.0, 0.4])

    def test_every_stretch_is_heard_on_its_own(self):
        class Word:
            start, end, word = 0.3, 0.6, " hi "

        class Part:
            start, end, text, words = 0.3, 0.6, " hi ", [Word]

        class Model:
            calls: list = []

            def transcribe(self, sound, **_):
                self.calls.append(len(sound))
                return iter([Part]), None

        heard = listening.hear(Model(), [0.0] * 16000 * 12, [{"s": 1.0, "e": 2.0}, {"s": 6.0, "e": 8.0}], "en", "")
        self.assertEqual([w["s"] for w in heard["words"]], [1.0, 6.0])
        self.assertEqual(len(Model.calls), 2)

    def test_it_says_which_model_listened(self):
        def loaded(name, **_):
            if name != listening.MODELS[-1]:
                raise OSError("not here")
            return "the large one"

        with mock.patch("qa.load_whisper_model", side_effect=loaded):
            self.assertEqual(listening.quickest_model(), (listening.MODELS[-1], "the large one"))

    def test_the_same_sound_has_the_same_name(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / "a.wav", Path(folder) / "b.wav"
            a.write_bytes(b"sound")
            b.write_bytes(b"sound")
            self.assertEqual(listening.kept_file(a, "x"), listening.kept_file(b, "x"))
            self.assertNotEqual(listening.kept_file(a, "x"), listening.kept_file(a, "y"))


if __name__ == "__main__":
    unittest.main()
