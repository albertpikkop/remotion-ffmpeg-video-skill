"""Tests for the words that stand straight on the picture: their places, colours, logo, face, and the finished video."""
from __future__ import annotations

import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))

import headline_panel as hp
import ink_choice
import screen_place
from audio_cuts import remap_plan_to_timeline
from qa import evaluate_safe_area
from schema import compute_timeline, validate_plan
from word_layout import NOTE_FONT, TEXT_FONT

W, H, FPS = 1080, 1920, 30
SAFE = {"enabled": True, "top_px": 285, "bottom_px": 672, "left_px": 65, "right_px": 65}
WALL, CHEST = [65, 420, 470, 900], [65, 1000, 1015, 1240]
JUMPER = [65, 960, 1015, 1248]
FOUR = ("Espresso", "Milk", "Beans", "Grinder")
SIX = ("Pour over", "Latte", "Cold brew", "Mocha", "Filter", "Cold foam")


# His last picture is held after his last word: without a slow zoom it would stand still
HOLD = {"t0": 9.0, "t1": 10.0, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.02}
HIS_FACE = [500, 400, 900, 960]


def words(text: str, start: float, step: float = 0.2) -> list[dict]:
    out, key = [], False
    for n, raw in enumerate(text.split()):
        key = key or raw.startswith("==")
        out.append({"t": round(start + n * step, 3), "text": raw.replace("==", ""), "key": key})
        key = key and not raw.rstrip(".,").endswith("==")
    return out


def base_plan() -> dict:
    return {
        "name": "panel-test", "fps": FPS, "width": W, "height": H, "placement": "ad",
        "source": {"path": "raw.mov"}, "pieces": [{"id": "p1", "start": 0.0, "end": 9.0}], "end_hold_s": 1.0,
        "headline_panel": {"enabled": True, "face_box": HIS_FACE, "pages": [
            {"kind": "phrase", "t0": 0.0, "t1": 3.0, "box": CHEST, "words": words("Good coffee starts with ==fresh beans== every day", 0.0)},
            {"kind": "stack", "t0": 3.0, "t1": 6.0, "box": WALL, "words_box": CHEST, "words": words("all ==by hand==", 5.0),
             "items": [{"t": round(3.2 + n * 0.4, 2), "text": text} for n, text in enumerate(FOUR)]},
            {"kind": "stack", "t0": 6.0, "t1": 9.0, "box": WALL,
             "items": [{"t": 6.0, "text": text, "tick_t": round(6.5 + n * 0.5, 2)} for n, text in enumerate(FOUR)]},
        ]},
        "shots": [{"t0": 0.0, "t1": 9.0, "kind": "talking"}, HOLD],
        "qa": {"safe_area": SAFE},
    }


def errors_of(plan: dict) -> list[str]:
    return validate_plan(plan, Path("."), check_files=False).errors


def with_panel(**changes) -> dict:
    plan = base_plan()
    return {**plan, "headline_panel": {**plan["headline_panel"], **changes}}


def with_page(index: int, **changes) -> dict:
    plan = base_plan()
    plan["headline_panel"]["pages"][index].update(changes)
    return plan


class PanelCase(unittest.TestCase):
    def assertRefused(self, plan: dict, sentence: str) -> None:
        found = errors_of(plan)
        self.assertTrue(any(sentence in e for e in found), f"{sentence!r} not in {found}")


class TestPanelRules(PanelCase):
    def test_a_good_panel_passes_and_is_counted(self):
        res = validate_plan(base_plan(), Path("."), check_files=False)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.summary["headline_page_count"], 3)

    def test_a_page_between_two_pictures_begins_where_the_template_puts_it(self):
        plan = base_plan()
        first, second = plan["headline_panel"]["pages"][:2]
        first["t1"] = second["t0"] = 3.15  # picture 94.5: the template rounds up
        spans = {s.page: (s.first, s.last) for s in hp.stretches(plan) if s.page in (0, 1)}
        self.assertEqual((spans[0], spans[1][0]), ((0, 94), 95))

    def test_an_absent_or_disabled_panel_changes_nothing(self):
        plan = with_panel(enabled=False)
        self.assertEqual(hp.validate_panel(plan, 10.0), [])
        self.assertIsNone(hp.panel_props(plan))
        self.assertIsNone(hp.panel_props({"name": "no-panel"}))

    def test_a_sentence_that_would_shrink_the_type_is_refused(self):
        self.assertRefused(with_page(0, words=words("extraordinarily " * 14, 0.0, 0.1)), "too long")

    def test_wrong_times_and_kinds_are_named(self):
        for change, expected in (({"t1": 0.0}, "invalid timing"), ({"kind": "poem"}, "kind must be"), ({"words": []}, "needs words"),
                                 ({"words": [{"t": 8.0, "text": "late"}]}, "timed outside"), ({"align": "right"}, "align must be"),
                                 ({"ink": "pink"}, "ink must be"), ({"box": [500, 400, 60, 900]}, "box must be"), ({"max_size": 900}, "max_size must be")):
            self.assertRefused(with_page(0, **change), expected)
        self.assertRefused(with_page(1, t0=2.0), "before the page before it ends")
        self.assertRefused(with_page(1, items=[]), "needs items")

    def test_nothing_else_may_sit_on_the_words(self):
        for extra in ({"captions": [{"t0": 0, "t1": 1, "text": "twice"}]},
                      {"memory_points": {"enabled": True, "layout": "overlay_plain", "top": 310, "margin_x": 65, "items": [{"t0": 0.1, "text": "a"}]}}):
            self.assertTrue(errors_of({**base_plan(), **extra}))

    def test_an_unknown_setting_is_named(self):
        self.assertRefused(with_panel(text_botom=600), "text_botom is not a setting")

    def test_banned_words_are_found_on_every_page(self):
        for term in ("fresh beans", "Grinder", "by hand"):
            self.assertRefused({**base_plan(), "banned_terms": [term]}, "Banned term")

    def test_ticks_need_a_box_a_moment_after_the_word_and_time_to_be_seen(self):
        late = [{"t": 6.0, "text": "Milk", "tick_t": 8.95}]
        self.assertRefused(with_page(2, items=late), "a tick comes after its word")
        self.assertRefused(with_page(2, items=[{"t": 7.0, "text": "Milk", "tick_t": 6.5}]), "a tick comes after its word")
        self.assertRefused(with_page(0, words=[{"t": 0.1, "text": "Milk", "tick_t": 1.0}]), "can be ticked")


class TestPlaces(PanelCase):
    def test_key_phrases_stay_on_one_line(self):
        rows = {w["text"]: w["y"] for w in hp.layout_pages(base_plan())[0]["words"]}
        self.assertEqual(rows["fresh"], rows["beans"])

    def test_the_plan_may_force_its_line_ends(self):
        first = [{**w, "br": w["text"] == "Fresh"} for w in words("Fresh beans today", 0.0)]
        placed = hp.layout_pages(with_page(0, words=first))[0]["words"]
        self.assertLess(placed[0]["y"], placed[1]["y"])
        self.assertEqual(placed[1]["y"], placed[2]["y"])

    def test_every_page_has_its_own_box(self):
        plan = base_plan()
        for page, box in ((0, CHEST), (2, WALL)):
            for b in (b for b in hp.text_boxes(plan) if b["page"] == page):
                self.assertTrue(b["x0"] >= box[0] - 0.1 and b["x1"] <= box[2] + 0.1 and b["y0"] >= box[1] - 0.1 and b["y1"] <= box[3] + 0.1, b)

    def test_every_word_sits_inside_the_ad_box_with_its_outline(self):
        report = evaluate_safe_area(base_plan())
        self.assertTrue(report["passed"], report["violations"])
        tight = copy.deepcopy(base_plan())
        tight["qa"]["safe_area"]["right_px"] = 400
        self.assertFalse(evaluate_safe_area(tight)["passed"])

    def test_a_letter_with_a_tail_to_the_left_stays_inside_the_margin(self):
        # "j" hangs out to the left of its own starting point; the line has to move right by that much.
        plan = with_page(0, words=words("just one spoon ==per cup== is enough", 0.0))
        found = [b for b in hp.text_boxes(plan) if b["page"] == 0]
        self.assertGreaterEqual(next(b for b in found if b["text"] == "just")["x0"], 65 - 0.1)
        self.assertLessEqual(max(b["x1"] for b in found), W - 65 + 0.1)

    def test_words_do_not_touch_each_other_or_their_outlines(self):
        for page in range(3):
            boxes = [b for b in hp.text_boxes(base_plan()) if b["page"] == page and not b["text"].startswith("tick")]
            for i, a in enumerate(boxes):
                for b in boxes[i + 1:]:
                    room = a["edge"] + b["edge"]
                    beside = a["x1"] + room <= b["x0"] or b["x1"] + room <= a["x0"]
                    self.assertTrue(beside or a["y1"] <= b["y0"] + 16 or b["y1"] <= a["y0"] + 16, (a, b))

    def test_the_four_words_come_back_at_the_same_place_to_be_ticked(self):
        said, ticked = (hp.layout_pages(base_plan())[i]["items"] for i in (1, 2))
        self.assertEqual([(w["text"], w["x"], w["y"], w["size"], w["marker"]) for w in said],
                         [(w["text"], w["x"], w["y"], w["size"], w["marker"]) for w in ticked])
        self.assertEqual(sorted(w["y"] for w in said), [w["y"] for w in said])
        for w in said:
            self.assertLess(w["marker"]["x"] + w["marker"]["side"], w["x"], "the little box stands before the word")

    def test_a_plain_list_has_no_boxes_and_starts_at_the_margin(self):
        plain = hp.layout_pages(with_page(1, boxes=False))[1]["items"]
        self.assertTrue(all("marker" not in w and w["x"] == WALL[0] for w in plain))

    def _six(self, **changes) -> dict:
        six = [{"t": round(3.1 + n * 0.3, 2), "text": text} for n, text in enumerate(SIX)]
        return with_page(1, **{"box": JUMPER, "items": six, "words": [], "boxes": False, "columns": 2, **changes})

    def test_a_list_can_be_ticked_without_boxes(self):
        """An ad must not show controls that do nothing, so it may draw the ticks and leave the little boxes out."""
        plan = with_page(2, boxes=False)
        self.assertEqual(errors_of(plan), [])
        boxed, bare = (hp.layout_pages(p)[2]["items"] for p in (base_plan(), plan))
        self.assertEqual([(w["text"], w["x"], w["y"], w["size"]) for w in bare], [(w["text"], w["x"], w["y"], w["size"]) for w in boxed])
        self.assertEqual([w["marker"]["boxed"] for w in [*boxed, *bare]], [True] * 4 + [False] * 4)
        self.assertEqual([i["tickFrame"] for i in hp.panel_props(plan)["pages"][2]["items"]], [195, 210, 225, 240])
        self.assertTrue(all("marker" not in w for w in hp.layout_pages(with_page(1, boxes=False))[1]["items"]))

    def test_six_words_stand_in_three_rows_of_two_that_read_like_text(self):
        plan = self._six()
        self.assertEqual(errors_of(plan), [])
        placed = hp.layout_pages(plan)[1]["items"]
        self.assertEqual([w["text"] for w in placed], list(SIX))
        rows = [placed[n:n + 2] for n in range(0, 6, 2)]
        self.assertTrue(all(left["y"] == right["y"] and left["x"] < right["x"] for left, right in rows))
        self.assertLess(rows[0][0]["y"], rows[1][0]["y"])
        self.assertLess(rows[1][0]["y"], rows[2][0]["y"])
        for column in (0, 1):
            self.assertEqual(len({row[column]["x"] for row in rows}), 1, "every column has one straight left edge")

    def test_two_columns_give_larger_words_that_keep_apart_inside_their_box(self):
        plan = self._six()
        boxes = [b for b in hp.text_boxes(plan) if b["page"] == 1]
        self.assertGreater(hp.layout_pages(plan)[1]["items"][0]["size"], 1.4 * hp.layout_pages(self._six(columns=1))[1]["items"][0]["size"])
        self.assertLess(max(b["x1"] for b in boxes[::2]) + 2 * boxes[0]["edge"] + 20, min(b["x0"] for b in boxes[1::2]))
        for b in boxes:
            self.assertTrue(b["x0"] >= JUMPER[0] - 0.1 and b["x1"] <= JUMPER[2] + 0.1 and b["y0"] >= JUMPER[1] - 0.1 and b["y1"] <= JUMPER[3] + 0.1, b)

    def test_an_odd_word_starts_the_last_row_and_a_single_word_needs_no_second_column(self):
        five = hp.layout_pages(self._six(items=[{"t": 3.1, "text": text} for text in SIX[:5]]))[1]["items"]
        self.assertEqual((five[4]["x"], five[4]["y"] > five[3]["y"]), (five[0]["x"], True))
        self.assertEqual([w["x"] for w in hp.layout_pages(self._six(items=[{"t": 3.1, "text": "Milk"}]))[1]["items"]], [JUMPER[0]])

    def test_the_four_words_can_be_ticked_in_two_columns(self):
        plan = with_page(2, box=JUMPER, columns=2)
        self.assertEqual(errors_of(plan), [])
        items = hp.layout_pages(plan)[2]["items"]
        for left, right in (items[:2], items[2:]):
            self.assertLess(left["marker"]["x"] + left["marker"]["side"], left["x"])
            self.assertLess(left["x"], right["marker"]["x"])
            self.assertLess(right["marker"]["x"] + right["marker"]["side"], right["x"])
        ticks = [b for b in hp.text_boxes(plan) if b["page"] == 2 and b["text"].startswith("tick")]
        self.assertEqual([(b["x0"], b["y0"]) for b in ticks], [(w["marker"]["x"], w["marker"]["y"]) for w in items])

    def test_three_words_stand_in_one_row_in_the_middle_of_their_box(self):
        three = [{"t": round(3.1 + n * 0.4, 2), "text": text, "tick_t": 5.0 + n * 0.3} for n, text in enumerate(("Espresso", "Grinder", "Beans"))]
        plan = self._six(items=three, boxes=True, columns=3, align="center", max_size=62)
        self.assertEqual(errors_of(plan), [])
        items = hp.layout_pages(plan)[1]["items"]
        self.assertEqual(len({w["y"] for w in items}), 1)
        boxes = [b for b in hp.text_boxes(plan) if b["page"] == 1]
        left, right = min(b["x0"] for b in boxes) - JUMPER[0], JUMPER[2] - max(b["x1"] for b in boxes)
        self.assertAlmostEqual(left, right, delta=10)
        self.assertTrue(left >= 0 and right >= 0)

    def test_other_columns_are_refused(self):
        for wrong in (0, 4, "two", None):
            self.assertRefused(self._six(columns=wrong), "columns must be one of")
        self.assertRefused(with_page(0, columns=2), "only a stack has them")

    def test_a_sentence_beside_the_list_needs_its_own_room(self):
        self.assertRefused(with_page(1, words_box=[65, 700, 1015, 940]), "runs into the stack")
        plan = base_plan()
        del plan["headline_panel"]["pages"][1]["words_box"]
        self.assertRefused(plan, "needs a words_box")

    def test_the_template_gets_frames_not_seconds(self):
        pages = hp.panel_props(base_plan())["pages"]
        self.assertEqual(pages[0]["words"][2]["litFrame"], 12)
        self.assertEqual([i["tickFrame"] for i in pages[2]["items"]], [195, 210, 225, 240])
        for left in ("t", "tick_t", "key", "tone"):
            self.assertNotIn(left, pages[2]["items"][0])

    def test_every_time_moves_with_the_tightened_cut(self):
        plan = base_plan()
        tight = [{"id": "p1_a", "start": 0.0, "end": 3.0}, {"id": "p1_b", "start": 4.0, "end": 9.0}]
        before, after = compute_timeline(plan), compute_timeline({**plan, "pieces": tight})
        pages = remap_plan_to_timeline(plan, before, after, tight)["headline_panel"]["pages"]
        self.assertAlmostEqual(pages[2]["t0"], 5.0, places=2)
        self.assertAlmostEqual(pages[2]["items"][1]["tick_t"], 6.0, places=2)
        self.assertAlmostEqual(pages[1]["words"][0]["t"], 4.0, places=2)
        self.assertEqual(plan["headline_panel"]["pages"][2]["t0"], 6.0, "the plan itself must not change")


class TestHisFaceStaysFree(PanelCase):
    def test_words_over_his_face_are_refused_by_name(self):
        self.assertRefused(with_page(0, box=[65, 500, 1015, 760]), "writes over his face")

    def test_his_face_is_looked_for_where_the_viewer_sees_it(self):
        plan = with_panel(face_box=[480, 500, 900, 1100])
        plan["headline_panel"]["pages"] = [{**plan["headline_panel"]["pages"][0], "box": [65, 1115, 1015, 1240]}]
        self.assertEqual(errors_of(plan), [])
        plan["shots"][0].update(scaleFrom=1.3, scaleTo=1.3)
        self.assertRefused(plan, "writes over his face")  # the same words, but he is larger now

    def test_a_scene_says_where_the_face_is_or_has_none(self):
        plan = with_page(0, box=[65, 500, 1015, 760])
        plan["shots"] = [{"t0": 0.0, "t1": 3.0, "kind": "broll_full", "clip": "hall", "zoomFrom": 1.0, "zoomTo": 1.0},
                         {"t0": 3.0, "t1": 9.0, "kind": "talking"}, HOLD]
        plan["broll"] = [{"id": "hall", "path": "hall.mov"}]
        self.assertEqual(errors_of(plan), [])
        plan["shots"][0]["faceBox"] = [0, 480, 540, 1400]
        self.assertRefused(plan, "writes over his face")


class TestThePictureFillsTheScreen(PanelCase):
    def test_a_shifted_or_shrunken_picture_is_refused(self):
        for change in ({"brollShiftY": 268}, {"scaleFrom": 0.9, "scaleTo": 0.9}):
            plan = base_plan()
            plan["shots"][0].update(change)
            self.assertRefused(plan, "does not fill the screen")
        larger = base_plan()
        larger["shots"][0].update(scaleFrom=1.05, scaleTo=1.05, brollShiftY=-30)
        self.assertEqual(errors_of(larger), [])

    def test_a_point_of_the_footage_is_found_on_the_screen(self):
        shots = [{"t0": 0.0, "t1": 3.0, "kind": "broll_full", "zoomFrom": 1.2, "zoomTo": 1.2, "origin": "50% 50%", "brollShiftY": 100}]
        self.assertEqual(screen_place.on_screen(shots, 18, 500, 900, FPS, (W, H)), (492.0, 988.0))


class TestLogoAndSmallLine(PanelCase):
    LOGO = {"path": "brand/light.svg", "dark_path": "brand/dark.svg", "box": [65, 290, 340, 66]}
    TAG = {"text": "==Free tasting==, Example Bay", "size": 40, "y": 342}

    def test_the_logo_is_handed_to_the_template_in_both_inks(self):
        plan = with_panel(logo=self.LOGO)
        self.assertEqual(errors_of(plan), [])
        self.assertEqual(hp.panel_props(plan, {"light": "l.svg", "dark": "d.svg"})["logo"],
                         {"light": "l.svg", "dark": "d.svg", "x": 65, "y": 290, "w": 340, "h": 66})
        self.assertIsNone(hp.panel_props(base_plan())["logo"])

    def test_a_logo_on_the_words_or_off_the_screen_is_refused(self):
        self.assertRefused(with_panel(logo={**self.LOGO, "box": [65, 560, 340, 66]}), "too close to the logo")
        self.assertRefused(with_panel(logo={**self.LOGO, "box": [900, 290, 340, 66]}), "off the screen")
        self.assertRefused(with_panel(logo={"path": "a.svg", "box": [65, 290, 340, 66]}), "dark_path")

    def test_the_logo_must_stay_clear_of_the_apps_own_buttons(self):
        self.assertTrue(evaluate_safe_area(with_panel(logo=self.LOGO))["passed"])
        high = with_panel(logo={**self.LOGO, "box": [65, 200, 340, 60]})
        self.assertTrue(any("logo" in v for v in evaluate_safe_area(high)["violations"]))

    def test_the_offer_stands_beside_the_logo_at_the_right_edge(self):
        plan = with_panel(logo=self.LOGO, tag=self.TAG)
        self.assertEqual(errors_of(plan), [])
        tag = hp.panel_props(plan)["tag"]
        self.assertEqual((tag["x"], tag["y"], tag["size"], tag["parts"][0]["text"]), (1015.0, 342.0, 40.0, self.TAG["text"]))
        self.assertEqual(tag["parts"][0]["from"], 0)
        self.assertGreater(tag["parts"][0]["to"], 100 * FPS)
        self.assertEqual(set(tag["paint"]), {"dark", "light"})

    def test_the_offer_may_change_and_step_aside(self):
        parts = [{"text": "Fresh coffee, Example Bay", "t0": 0.0, "t1": 3.0}, {"text": "Free tasting, Example Bay", "t0": 6.0, "t1": 9.0}]
        plan = with_panel(logo=self.LOGO, tag={"size": 40, "y": 342, "parts": parts})
        self.assertEqual(errors_of(plan), [])
        self.assertEqual([(p["text"], p["from"], p["to"]) for p in hp.panel_props(plan)["tag"]["parts"]],
                         [("Fresh coffee, Example Bay", 0, 90), ("Free tasting, Example Bay", 180, 270)])
        self.assertEqual([t for w, t in hp.panel_texts(plan) if w == "headline_panel.tag"], [p["text"] for p in parts])
        shown = [[b["text"] for b in hp.fixed_boxes(plan, page) if b["text"] != "logo"] for page in plan["headline_panel"]["pages"]]
        self.assertEqual(shown, [["tag"], [], ["tag"]])
        later = hp.remap_panel(plan["headline_panel"], lambda t: t / 2)["tag"]["parts"]
        self.assertEqual([(p["t0"], p["t1"]) for p in later], [(0.0, 1.5), (3.0, 4.5)])
        for wrong, sentence in (([{**parts[0], "t1": 0.0}], "follow each other"), ([parts[0], {**parts[1], "t0": 2.0}], "follow each other"),
                                ([parts[0], {**parts[1], "text": " "}], "must not be empty"), ([{"text": "Free"}], "needs text"),
                                ([parts[0], {**parts[1], "text": "A free tasting of thirty minutes, 12 Sample Street, Example Bay"}], "too wide")):
            self.assertRefused(with_panel(logo=self.LOGO, tag={"size": 40, "y": 342, "parts": wrong}), sentence)

    def test_an_offer_that_cannot_be_read_is_refused(self):
        for change, sentence in (({"text": "==  =="}, "must not be empty"), ({"size": 20}, "size must be"), ({"y": 440}, "too close to the tag"),
                                 ({"text": "A free tasting of thirty minutes, 12 Sample Street, Example Bay"}, "too wide")):
            self.assertRefused(with_page_box_under(self.LOGO, {**self.TAG, **change}), sentence)
        self.assertRefused(with_panel(tag={"text": "Free"}), "needs text")

    def test_the_offer_is_read_for_banned_words_and_kept_off_the_apps_own_buttons(self):
        self.assertIn(("headline_panel.tag", "Free tasting, Example Bay"), hp.panel_texts(with_panel(tag=self.TAG)))
        found, _ = hp.safe_area_violations(with_panel(tag={**self.TAG, "y": 120}), {"x0": 65, "x1": 1015, "y0": 285, "y1": 1248})
        self.assertTrue(any("tag" in line for line in found), found)

    def test_a_small_line_stands_under_the_words_and_inside_their_box(self):
        plan = with_page(0, note="Example Bay, 2031")
        boxes = [b for b in hp.text_boxes(plan) if b["page"] == 0]
        note = next(b for b in boxes if b.get("note"))
        self.assertGreater(note["y0"], max(b["y1"] for b in boxes if b is not note) + 6)
        self.assertLessEqual(note["y1"], CHEST[3])
        self.assertTrue(any("Example Bay" in text for _, text in hp.panel_texts(plan)))


    def test_a_place_label_may_stand_on_its_own_and_takes_no_room_from_the_words(self):
        plan = with_page(0, note="Example Bay, 2031", note_at=[65, 330, 38])
        self.assertEqual(errors_of(plan), [])
        page = hp.layout_pages(plan)[0]
        self.assertEqual(page["note"], {"x": 65.0, "y": 330.0, "size": 38.0, "text": "Example Bay, 2031"})
        self.assertEqual(page["words"], hp.layout_pages(base_plan())[0]["words"])
        self.assertTrue(evaluate_safe_area(plan)["passed"])
        for wrong in ([65, 330], [65, 330, 90], "top"):
            self.assertRefused(with_page(0, note="Example Bay, 2031", note_at=wrong), "note_at must be")
        self.assertRefused(with_page(0, note_at=[65, 330, 38]), "note_at must be")


    def test_a_place_label_may_stand_right_above_the_words(self):
        low = [65, 1060, 1015, 1240]
        for align in ("left", "center"):
            plan = with_page(0, box=low, note="Sample Roastery, 2031", note_above=57, align=align)
            self.assertEqual(errors_of(plan), [])
            boxes = [b for b in hp.text_boxes(plan) if b["page"] == 0]
            note, said = next(b for b in boxes if b.get("note")), [b for b in boxes if not b.get("note")]
            free = min(b["y0"] for b in said) - note["y1"]
            self.assertTrue(4 <= free <= 40, free)
            middle = (note["x0"] + note["x1"]) / 2
            self.assertAlmostEqual(note["x0"] if align == "left" else middle, 65 if align == "left" else 540, delta=8)
            self.assertEqual(hp.layout_pages(plan)[0]["words"], hp.layout_pages(with_page(0, box=low, align=align))[0]["words"])
        for wrong in ({"note_above": 90}, {"note_above": "big"}, {"note_above": 57, "note_at": [65, 330, 38]}):
            self.assertRefused(with_page(0, note="Sample Roastery, 2031", **wrong), "note_above")
        self.assertRefused(with_page(0, note_above=57), "note_above")


class TestTheRowUnderTheWords(PanelCase):
    """He stands close to the camera: the words are on his jumper, the logo and the offer in one row under them."""
    ROW = {"logo": {"path": "light.svg", "dark_path": "dark.svg", "box": [65, 1200, 236, 46]}, "tag": {"text": "Free tasting, Example Bay", "size": 38, "y": 1238}}

    def _close(self, **changes) -> dict:
        plan = with_panel(**{**self.ROW, "face_box": [235, 130, 890, 970], **changes})
        plan["headline_panel"]["pages"] = [{**plan["headline_panel"]["pages"][0], "t1": 9.0, "box": [65, 985, 1015, 1180], "align": "center"}]
        return plan

    def test_the_row_stands_under_the_words_and_above_the_apps_own_buttons(self):
        plan = self._close()
        self.assertEqual(errors_of(plan), [])
        self.assertTrue(evaluate_safe_area(plan)["passed"], evaluate_safe_area(plan)["violations"])
        self.assertLess(max(b["y1"] for b in hp.text_boxes(plan)), min(b["y0"] for b in hp.fixed_boxes(plan)))
        low = self._close(tag={**self.ROW["tag"], "y": 1262})
        self.assertTrue(any("tag" in v for v in evaluate_safe_area(low)["violations"]))

    def test_words_that_come_down_to_the_row_are_refused(self):
        plan = self._close()
        plan["headline_panel"]["pages"][0]["box"] = [65, 1040, 1015, 1240]
        self.assertRefused(plan, "too close to the")

    def test_the_row_is_refused_on_his_face_unless_that_shot_goes_without_it(self):
        plan = self._close(face_box=None)
        plan["headline_panel"]["pages"][0]["box"] = [560, 500, 1015, 900]
        plan["shots"] = [{"t0": 0.0, "t1": 9.0, "kind": "broll_full", "clip": "hall", "zoomFrom": 1.0, "zoomTo": 1.0, "faceBox": [0, 470, 545, 1400]},
                         {**HOLD, "faceBox": HIS_FACE}]
        plan["broll"] = [{"id": "hall", "path": "hall.mov"}]
        self.assertRefused(plan, "the logo stands on a face")
        plan["shots"][0]["logoInk"] = "none"
        self.assertEqual(errors_of(plan), [])
        plan["headline_panel"]["pages"][0]["box"] = [560, 1000, 1015, 1240]
        self.assertEqual(errors_of(plan), [], "without the row its place is free")
        plan["shots"][0]["logoInk"] = "pink"
        self.assertRefused(plan, "logoInk must be one of")

    def test_the_offer_steps_aside_for_his_face_and_the_logo_stays(self):
        plan = self._close(face_box=None)
        plan["headline_panel"]["pages"][0]["box"] = [65, 400, 1015, 640]
        plan["shots"] = [{"t0": 0.0, "t1": 9.0, "kind": "broll_full", "clip": "shop", "zoomFrom": 1.0, "zoomTo": 1.0, "faceBox": [450, 700, 1080, 1560]},
                         {**HOLD, "faceBox": HIS_FACE}]
        plan["broll"] = [{"id": "shop", "path": "shop.mov"}]
        self.assertRefused(plan, "the line beside the logo stands on a face")
        size, line = (self.ROW["tag"][k] for k in ("size", "y"))
        plan["headline_panel"]["tag"] = {"size": size, "y": line, "parts": [{"text": "Free tasting", "t0": 9.0, "t1": 10.0}]}
        self.assertEqual(errors_of(plan), [])


def with_page_box_under(logo: dict, tag: dict) -> dict:
    plan = with_panel(logo=logo, tag=tag, face_box=None)
    plan["headline_panel"]["pages"][0]["box"] = [65, 400, 1015, 640]
    return plan


def grey_video(folder: Path, name: str, top: int, bottom: int, seconds: float = 1.0) -> Path:
    """A clip whose upper 900 lines and lower rest have two different greys."""
    out = folder / name
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{top:02x}{top:02x}{top:02x}:s={W}x900:r={FPS}:d={seconds}",
                    "-f", "lavfi", "-i", f"color=c=0x{bottom:02x}{bottom:02x}{bottom:02x}:s={W}x{H - 900}:r={FPS}:d={seconds}", "-filter_complex",
                    "[0][1]vstack,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10",
                    str(out)], check=True, stdin=subprocess.DEVNULL)
    return out


class TestInk(PanelCase):
    def test_dark_letters_on_a_light_wall_and_white_ones_with_an_outline_elsewhere(self):
        plan = with_panel(logo=TestLogoAndSmallLine.LOGO, tag=TestLogoAndSmallLine.TAG)
        plan["shots"] = [{"t0": 0.0, "t1": 3.0, "kind": "talking"}, {"t0": 3.0, "t1": 9.0, "kind": "broll_full", "clip": "night", "zoomFrom": 1.0},
                         HOLD]
        with tempfile.TemporaryDirectory() as tmp:
            spine = grey_video(Path(tmp), "spine.mp4", 215, 60, 10.0)  # a light wall, a dark shirt
            grey_video(Path(tmp), "night.mp4", 40, 220, 6.0)
            inked = ink_choice.fill_in(plan, spine, Path(tmp))
        self.assertEqual([p["ink"] for p in inked["headline_panel"]["pages"]], ["light", "light", "light"])
        self.assertEqual([s["logoInk"] for s in inked["shots"]], ["dark", "light", "dark"])
        self.assertNotIn("ink", plan["headline_panel"]["pages"][0], "the plan itself must not change")

    def test_a_page_on_the_wall_is_dark_unless_the_plan_says_otherwise(self):
        plan = with_page(2, ink="light")
        plan["headline_panel"]["pages"][1] = {**plan["headline_panel"]["pages"][1], "words": [], "ink": "auto"}
        with tempfile.TemporaryDirectory() as tmp:
            inked = ink_choice.fill_in(plan, grey_video(Path(tmp), "spine.mp4", 215, 60, 10.0), Path(tmp))
        self.assertEqual([p["ink"] for p in inked["headline_panel"]["pages"]], ["light", "dark", "light"])

    def test_bad_is_red_good_is_green_and_both_are_outlined_on_every_ground(self):
        for ink in ("dark", "light"):
            self.assertEqual(hp.paint({"tone": "bad"}, ink), {"fill": hp.TONES["bad"], "edge": hp.TONE_EDGE})
            self.assertEqual(hp.paint({"tone": "good"}, ink), {"fill": hp.TONES["good"], "edge": hp.TONE_EDGE})
        self.assertIsNone(hp.paint({}, "dark")["edge"])
        self.assertEqual(hp.paint({}, "light")["edge"], hp.TONE_EDGE)


def draw_page(plan: dict, page: dict, ground: str, skip: str = "") -> Image.Image:
    """The page as the template draws it at its end, by the same positions; `skip` leaves one word out."""
    im = Image.new("RGB", (W, H), ground)
    draw = ImageDraw.Draw(im)

    def put(part: dict, font: Path, look: dict) -> None:
        edge = {"stroke_width": int(part["size"] * 0.06), "stroke_fill": look["edge"]} if look["edge"] else {}
        draw.text((part["x"], part["y"]), part["text"], font=ImageFont.truetype(str(font), int(part["size"])), fill=look["fill"], anchor="ls", **edge)

    for part in page.get("words", []) + page.get("items", []):
        if part["text"] != skip:
            put(part, TEXT_FONT, hp.paint(part, page["ink"]))
        if "tick_t" in part and skip != "tick":
            m = part["marker"]
            draw.line([(m["x"], m["y"] + m["side"] / 2), (m["x"] + m["side"] * 0.4, m["y"] + m["side"] * 0.9), (m["x"] + m["side"], m["y"])],
                      fill=hp.TONES["good"], width=12)
    if "note" in page:
        put(page["note"], NOTE_FONT, hp.paint({}, page["ink"]))
    return im


def make_video(plan: dict, folder: Path, ground: str, skip: str = "") -> Path:
    lines = []
    for n, page in enumerate(hp.layout_pages(plan)):
        draw_page(plan, page, ground, skip).save(folder / f"page{n}.png")
        lines += [f"file 'page{n}.png'", f"duration {page['t1'] - page['t0']}"]
    (folder / "list.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = folder / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", str(folder / "list.txt"), "-vf", f"fps={FPS}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", str(out)], check=True, stdin=subprocess.DEVNULL)
    return out


class TestWordsAreReallyDrawn(PanelCase):
    def _report(self, ink: str, ground: str, skip: str = "") -> dict:
        plan = base_plan()
        plan["headline_panel"]["pages"] = [{**p, "ink": ink} for p in plan["headline_panel"]["pages"]]
        with tempfile.TemporaryDirectory() as tmp:
            return hp.measure_words(make_video(plan, Path(tmp), ground, skip), plan)

    def test_a_full_video_passes_on_a_light_and_on_a_dark_ground(self):
        self.assertTrue(self._report("dark", "#BEE8D0")["passed"])
        self.assertTrue(self._report("light", "#1B2430")["passed"])

    def test_a_missing_word_or_tick_is_named(self):
        for skip, expected in (("Grinder", "Grinder"), ("tick", "tick Milk")):
            report = self._report("dark", "#BEE8D0", skip)
            self.assertFalse(report["passed"])
            self.assertTrue(any(expected in line for line in report["weak"]), report["weak"])


if __name__ == "__main__":
    unittest.main()
