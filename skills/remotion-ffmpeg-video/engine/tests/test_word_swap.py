"""Tests for the last word of a page that gives way to another one: shot off the wall, or knocked away by his hand."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(ENGINE_DIR / "tests"))

import headline_panel as hp
import word_swap
from qa import evaluate_safe_area
from test_headline_panel import CHEST, H, W, base_plan, errors_of, words

SCENE = {"t0": 0.0, "t1": 3.0, "kind": "broll_full", "clip": "throw", "zoomFrom": 1.0, "zoomTo": 1.0}


def swap_plan(**changes) -> dict:
    plan = base_plan()
    plan["headline_panel"]["pages"][0] = {
        "kind": "phrase", "t0": 0.0, "t1": 3.0, "box": CHEST, "words": [{**w, "t": 0.0} for w in words("Beans in an open bag are STALE", 0.0)],
        "swap": {"to": "FRESH", "out_t": 0.6, "load_t": 1.1, "in_t": 1.7, "hand": [[0.6, 500, 900], [1.7, 480, 920]], **changes}}
    return plan


class TestWordSwap(unittest.TestCase):
    def test_a_good_swap_passes_and_stays_inside_the_ad_box(self):
        self.assertEqual(errors_of(swap_plan()), [])
        self.assertTrue(evaluate_safe_area(swap_plan())["passed"])

    def test_the_new_word_stands_exactly_where_the_old_one_stood(self):
        page = hp.layout_pages(swap_plan())[0]
        old, new = page["words"][-1], page["swap"]
        self.assertEqual((old["text"], new["text"]), ("STALE", "FRESH"))
        self.assertEqual((old["x"], old["y"], old["size"]), (new["x"], new["y"], new["size"]))
        self.assertEqual("".join(letter["text"] for letter in new["letters"]), "FRESH")
        xs = [letter["x"] for letter in new["letters"]]
        self.assertEqual(xs, sorted(xs))

    def test_the_old_word_is_red_and_the_new_one_green(self):
        page = hp.panel_props(swap_plan())["pages"][0]
        self.assertEqual((page["words"][-1]["fill"], page["swap"]["fill"]), (hp.TONES["bad"], hp.TONES["good"]))
        self.assertEqual((page["words"][-1]["edge"], page["swap"]["edge"]), (hp.TONE_EDGE, hp.TONE_EDGE))

    def test_the_longer_word_decides_the_size(self):
        for to in ("FRESH", "FRESH-EVERY-DAY"):
            new = hp.layout_pages(swap_plan(to=to))[0]["swap"]
            self.assertLessEqual(new["x"] + new["width"], W - 65 + 1)

    def test_bad_swaps_are_refused(self):
        for key, value in {"to": "", "out_t": 1.2, "in_t": 2.7, "hand": []}.items():
            self.assertTrue(errors_of(swap_plan(**{key: value})), key)
        self.assertTrue(errors_of(swap_plan(to="two words")))
        self.assertTrue(errors_of(swap_plan(hand=[[0.6, 500, 900], [0.6, 480, 920]])))
        self.assertTrue(errors_of(swap_plan(hand=[[0.6, 5000, 900]])))
        plan = swap_plan()
        del plan["headline_panel"]["pages"][0]["swap"]["load_t"]
        self.assertTrue(errors_of(plan))
        plan = base_plan()
        plan["headline_panel"]["pages"][2]["swap"] = swap_plan()["headline_panel"]["pages"][0]["swap"]
        self.assertTrue(any("phrase page" in e for e in errors_of(plan)))

    def test_banned_words_are_found_in_the_new_word(self):
        self.assertTrue(errors_of({**swap_plan(to="FOREVER"), "banned_terms": ["forever"]}))

    def test_times_and_hand_reach_the_template_in_frames_and_screen_pixels(self):
        swap = hp.panel_props(swap_plan())["pages"][0]["swap"]
        self.assertEqual((swap["outFrame"], swap["hitFrame"], swap["loadFrame"]), (18, 18 + word_swap.HIT, 33))
        self.assertEqual((swap["letters"][0]["from"], swap["letters"][-1]["to"]), (51, 51 + 4 * word_swap.STEP + word_swap.FLY))
        self.assertEqual(swap["hand"], [[18, 500.0, 900.0], [51, 480.0, 920.0]])

    def test_the_hand_follows_the_size_and_place_of_a_scene(self):
        plan = swap_plan()
        talking, end = plan["shots"]
        plan["shots"] = [{**SCENE, "zoomFrom": 1.2, "zoomTo": 1.2, "origin": "50% 50%", "brollShiftY": 100}, {**talking, "t0": 3.0}, end]
        self.assertEqual(hp.panel_props(plan)["pages"][0]["swap"]["hand"][0],
                         [18, round(W / 2 + (500 - W / 2) * 1.2, 1), round(H / 2 + (900 - H / 2) * 1.2 + 100, 1)])

    def test_over_a_scene_the_swap_keeps_the_clock_of_the_clip(self):
        plan = swap_plan()
        tighter = lambda t: round(t if t < 0.5 else t - 0.2, 3)  # noqa: E731  a pause at 0.5 s was shortened by 0.2 s
        moved = hp.remap_panel(plan["headline_panel"], tighter, [SCENE])["pages"][0]
        self.assertEqual((moved["swap"]["out_t"], moved["swap"]["load_t"], moved["swap"]["in_t"]), (0.6, 1.1, 1.7))
        self.assertEqual([h[0] for h in moved["swap"]["hand"]], [0.6, 1.7])
        self.assertEqual(moved["t1"], 2.8)
        with self.assertRaisesRegex(ValueError, "new word stands"):
            hp.remap_panel(plan["headline_panel"], lambda t: round(t if t < 0.5 else t - 0.8, 3), [SCENE])

    def test_over_his_own_picture_the_swap_moves_with_the_cut(self):
        moved = hp.remap_panel(swap_plan()["headline_panel"], lambda t: round(t - 0.2, 3))["pages"][0]["swap"]
        self.assertEqual((moved["out_t"], moved["load_t"], moved["in_t"]), (0.4, 0.9, 1.5))
        self.assertEqual(moved["hand"], [[0.4, 500, 900], [1.5, 480, 920]])

    def test_the_finished_video_is_checked_for_the_new_word_only(self):
        boxes = [b for b in hp.text_boxes(swap_plan()) if b["page"] == 0]
        self.assertEqual([b["text"] for b in boxes if b.get("gone")], ["STALE"])
        self.assertEqual([(b["text"], b["color"]) for b in boxes if b.get("color") and not b.get("gone")], [("FRESH", hp.TONES["good"])])


def knock_plan(**changes) -> dict:
    plan = swap_plan()
    page = plan["headline_panel"]["pages"][0]
    page["words"] = [*page["words"][:-1], {**page["words"][-1], "text": "FRESH"}]
    page["swap"] = {"how": "knock", "to": "STALE", "tone": "bad", "hit_t": 1.2, "land_t": 1.4, "push": [700, -40], **changes}
    return plan


class TestKnock(unittest.TestCase):
    def test_a_good_word_is_knocked_away_and_a_bad_one_lands_in_its_place(self):
        self.assertEqual(errors_of(knock_plan()), [])
        self.assertTrue(evaluate_safe_area(knock_plan())["passed"])
        page = hp.panel_props(knock_plan())["pages"][0]
        old, new = page["words"][-1], page["swap"]
        self.assertEqual((old["text"], old["fill"], new["text"], new["fill"]), ("FRESH", hp.TONES["good"], "STALE", hp.TONES["bad"]))
        self.assertEqual((old["x"], old["y"], old["size"]), (new["x"], new["y"], new["size"]))
        self.assertEqual((new["how"], new["hitFrame"], new["landFrame"], new["push"]), ("knock", 36, 42, [700.0, -40.0]))
        self.assertNotIn("letters", new)

    def test_it_may_go_the_other_way_round(self):
        page = hp.panel_props(knock_plan(to="FRESH", tone="good"))["pages"][0]
        self.assertEqual((page["words"][-1]["fill"], page["swap"]["fill"]), (hp.TONES["bad"], hp.TONES["good"]))

    def test_bad_knocks_are_refused(self):
        for change in ({"to": "two words"}, {"tone": "pink"}, {"how": "magic"}, {"land_t": 1.1}, {"land_t": 2.8}, {"push": [20, 10]}, {"push": None}, {"hit_t": -0.2}):
            self.assertTrue(errors_of(knock_plan(**change)), change)

    def test_the_knock_moves_with_the_tightened_cut(self):
        moved = hp.remap_panel(knock_plan()["headline_panel"], lambda t: round(t - 0.2, 3))["pages"][0]["swap"]
        self.assertEqual((moved["hit_t"], moved["land_t"], moved["push"]), (1.0, 1.2, [700, -40]))
        self.assertNotIn("hand", moved)

    def test_the_finished_video_is_checked_for_the_word_that_landed(self):
        boxes = [b for b in hp.text_boxes(knock_plan()) if b["page"] == 0]
        self.assertEqual([b["text"] for b in boxes if b.get("gone")], ["FRESH"])
        self.assertEqual([(b["text"], b["color"]) for b in boxes if b.get("color") and not b.get("gone")], [("STALE", hp.TONES["bad"])])


if __name__ == "__main__":
    unittest.main()
