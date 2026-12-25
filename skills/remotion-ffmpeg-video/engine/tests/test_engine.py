"""Unit tests for Raw-to-Reel Engine: schema, security allowlists, QA, atomic freeze, env compat, and public-safety guard."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import struct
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

from audio_cuts import (
    crossfade_pcm_segments,
    detect_speech_mask,
    fade_tail,
    find_silences_between_speech,
    remap_plan_to_timeline,
    remap_timestamp,
    tighten_pieces_from_waveform,
)
from privacy_blur import blur_band_normconv, make_zone_mask
from qa import (
    check_banned_terms_text,
    check_faststart_moov_first,
    evaluate_cut_gaps,
    evaluate_safe_area,
    filter_hallucinated_silence_words,
    freeze_mp4_atomic,
    load_whisper_model,
    whisper_local_files_only,
)
from remotion_env import prepare_remotion_workspace
from schema import (
    compute_timeline,
    is_valid_crop_coord,
    is_valid_slug,
    load_plan,
    map_source_to_timeline,
    map_timeline_to_source,
    validate_plan,
)
import spine
from spine import _build_aroll_vf, _prepare_broll_clip


def _base_plan() -> dict:
    return {
        "name": "unit-test-reel",
        "title": "Unit Test Sample Reel",
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "caption_y": 1255,
        "source": {"path": "raw-speaker.mov"},
        "pieces": [
            {"id": "p1", "start": 0.5, "end": 10.5},
            {"id": "p2", "start": 12.0, "end": 20.0},
        ],
        "end_hold_s": 1.0,
        "broll": [
            {"id": "B1", "path": "broll-1.mp4", "speed": 0.7},
            {"id": "B2", "path": "broll-2.mp4", "speed": 0.65},
        ],
        "shots": [
            {"t0": 0.0, "t1": 6.0, "kind": "talking", "scaleFrom": 1.2, "scaleTo": 1.25},
            {"t0": 6.0, "t1": 10.0, "kind": "pip_speaker_over_broll", "clip": "B1"},
            {"t0": 10.0, "t1": 14.0, "kind": "letterbox_3box", "clip": "B1", "clip2": "B2"},
            {"t0": 14.0, "t1": 18.0, "kind": "talking", "scaleFrom": 1.2, "scaleTo": 1.24},
            {"t0": 18.0, "t1": 19.0, "kind": "end_hold", "scaleFrom": 1.24, "scaleTo": 1.3},
        ],
        "fact_cards": [
            {"t0": 0.0, "t1": 5.5, "kicker": "Tip 1", "headline": "Clean ==Card=="},
            {"t0": 10.1, "t1": 13.8, "top": 1032, "kicker": "Tip 2", "headline": "Lower Band ==Card=="},
        ],
        "captions": [
            {"t0": 0.0, "t1": 2.0, "text": "Three quick fixes for coffee", "highlights": ["Three quick fixes"]},
        ],
        "end_cta": {
            "enabled": True,
            "start_s": 16.5,
            "badge": "Save",
            "title": "Sample ==Roasters==",
            "phone": "+1 555 010 0199",
            "handle": "@northside.example",
        },
        "banned_terms": ["CompetitorBrand", "555-0199-old", "forbidden phrase"],
    }


class TestSchemaValidation(unittest.TestCase):
    def test_valid_plan_passes_with_skip_file_check(self):
        plan = _base_plan()
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Unexpected errors: {res.errors}")
        self.assertEqual(res.summary["total_seconds"], 19.0)
        self.assertEqual(res.summary["cut_times_s"], [10.0])

    def test_sample_plan_in_examples_is_valid(self):
        sample_path = ENGINE_DIR / "examples" / "sample-reel-plan.json"
        self.assertTrue(sample_path.is_file())
        plan = load_plan(sample_path)
        res = validate_plan(plan, sample_path.parent, check_files=False)
        self.assertTrue(res.ok, f"Sample plan failed validation: {res.errors}")

    def test_slug_validation_rejects_traversal_quotes_spaces_and_newlines(self):
        bad_slugs = [".", "..", "../escape", "a/b", "a\\b", "foo..bar", "p1'x", "p1 x", "p1\nfile", ".hidden", ""]
        for s in bad_slugs:
            self.assertFalse(is_valid_slug(s), f"Slug {s!r} should be rejected")

        # Plan name traversal
        plan = _base_plan()
        plan["name"] = "../evil"
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("Plan 'name'" in e for e in res.errors))

        # Piece ID traversal & concat injection
        plan2 = _base_plan()
        plan2["pieces"][0]["id"] = "p1'\nfile '/etc/passwd"
        res2 = validate_plan(plan2, Path("."), check_files=False)
        self.assertFalse(res2.ok)
        self.assertTrue(any("pieces[0].id" in e for e in res2.errors))

        # Duplicate piece ID
        plan3 = _base_plan()
        plan3["pieces"][1]["id"] = "p1"
        res3 = validate_plan(plan3, Path("."), check_files=False)
        self.assertFalse(res3.ok)
        self.assertTrue(any("Duplicate piece id" in e for e in res3.errors))

        # B-roll ID traversal & duplicate
        plan4 = _base_plan()
        plan4["broll"][0]["id"] = "../bad"
        res4 = validate_plan(plan4, Path("."), check_files=False)
        self.assertFalse(res4.ok)
        self.assertTrue(any("broll[0].id" in e for e in res4.errors))

        plan5 = _base_plan()
        plan5["broll"][1]["id"] = "B1"
        res5 = validate_plan(plan5, Path("."), check_files=False)
        self.assertFalse(res5.ok)
        self.assertTrue(any("Duplicate broll id" in e for e in res5.errors))

    def test_crop_expression_allowlist_accepts_math_and_rejects_injection(self):
        self.assertTrue(is_valid_crop_coord(424))
        self.assertTrue(is_valid_crop_coord("if(lt(t,4.2),476,max(310,476-166*(t-4.2)/3.4))"))

        bad_exprs = [
            "100:200",
            "100;drawbox=0:0:100:100",
            "100,scale=1:1:eval=frame",
            "100'test",
            "100\"test",
            "100[out]",
            "100\n200",
            "",
            True,
        ]
        # Note: comma is allowed inside FFmpeg if(lt(t,4.2),...) expressions, so test colon/semicolon/quotes/brackets/newlines
        strict_bad = [e for e in bad_exprs if e != "100,scale=1:1:eval=frame"]
        strict_bad.append("100,scale=1:1")
        for expr in strict_bad:
            self.assertFalse(is_valid_crop_coord(expr), f"Crop coord {expr!r} should be rejected")

        plan = _base_plan()
        plan["pieces"][0]["crop"] = {"x": "100;scale=1:1", "y": 424, "w": 604, "h": 1072}
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("crop.x" in e for e in res.errors))

        with self.assertRaises(ValueError):
            _build_aroll_vf(1080, 1920, 30, {"x": "100'evil", "y": 0, "w": 500, "h": 500})

    def test_missing_source_file_fails(self):
        plan = _base_plan()
        with tempfile.TemporaryDirectory() as td:
            res = validate_plan(plan, Path(td), check_files=True)
            self.assertFalse(res.ok)
            self.assertTrue(any("Source file not found" in e for e in res.errors))

    def test_invalid_timestamps_and_shot_gaps_fail(self):
        plan = _base_plan()
        plan["pieces"][0]["end"] = 0.2
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("invalid range" in e for e in res.errors))

        plan2 = _base_plan()
        plan2["shots"][1]["t0"] = 7.5
        res2 = validate_plan(plan2, Path("."), check_files=False)
        self.assertFalse(res2.ok)
        self.assertTrue(any("Uncovered shot gap" in e for e in res2.errors))

    def test_undeclared_broll_clip_fails(self):
        plan = _base_plan()
        plan["shots"][1]["clip"] = "MISSING_CLIP"
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("undeclared broll clip" in e for e in res.errors))

    def test_invalid_card_and_caption_positions_fail(self):
        plan = _base_plan()
        plan["fact_cards"][0]["top"] = 700
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("outside safe top strip" in e for e in res.errors))

        plan2 = _base_plan()
        plan2["caption_y"] = 1600
        res2 = validate_plan(plan2, Path("."), check_files=False)
        self.assertFalse(res2.ok)
        self.assertTrue(any("caption_y=1600" in e for e in res2.errors))

    def test_banned_term_in_captions_or_cards_fails_upfront(self):
        plan = _base_plan()
        plan["captions"][0]["text"] = "Try CompetitorBrand beans today"
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("Banned term 'CompetitorBrand'" in e for e in res.errors))

        plan2 = _base_plan()
        plan2["end_cta"]["phone"] = "Call 555-0199-old"
        res2 = validate_plan(plan2, Path("."), check_files=False)
        self.assertFalse(res2.ok)
        self.assertTrue(any("555-0199-old" in e for e in res2.errors))

    def test_privacy_blur_bounds_validation(self):
        plan = _base_plan()
        plan["privacy_blur"] = {"enabled": True, "regions": [{"x0": 0, "y0": 800, "x1": 2000, "y1": 1000}]}
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("out of canvas" in e for e in res.errors))

    def test_timeline_to_source_mapping(self):
        plan = _base_plan()
        tmap = compute_timeline(plan)
        self.assertAlmostEqual(map_timeline_to_source(0.0, tmap), 0.5, places=3)
        self.assertAlmostEqual(map_timeline_to_source(5.0, tmap), 5.5, places=3)
        self.assertAlmostEqual(map_timeline_to_source(11.0, tmap), 13.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(5.5, tmap), 5.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(11.2, tmap), 10.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(13.0, tmap), 11.0, places=3)

    def test_lines_in_another_order_keep_their_own_times(self) -> None:
        """A cut may open with a line he said last: every moment still lands on its own piece."""
        order = {"fps": 30, "end_hold_s": 1.0, "pieces": [
            {"id": "last_said", "start": 60.0, "end": 64.0}, {"id": "first_said", "start": 10.0, "end": 12.0},
            {"id": "middle", "start": 30.0, "end": 33.0}]}
        tmap = compute_timeline(order)
        self.assertAlmostEqual(map_source_to_timeline(61.0, tmap), 1.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(11.0, tmap), 5.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(31.0, tmap), 7.0, places=3)
        # a moment trimmed off a line stays with that line
        self.assertAlmostEqual(map_source_to_timeline(9.9, tmap), 4.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(33.1, tmap), 9.0, places=3)
        self.assertAlmostEqual(map_source_to_timeline(59.9, tmap), 0.0, places=3)

    def test_a_moment_stays_on_its_own_line_when_the_cut_is_tightened(self) -> None:
        """The start of a line was trimmed, and another line ends right before it in the recording."""
        planned = {"fps": 30, "end_hold_s": 1.0, "pieces": [
            {"id": "answer", "start": 60.0, "end": 64.0}, {"id": "question", "start": 56.0, "end": 59.9}]}
        tight = {**planned, "pieces": [{"id": "answer_a", "start": 60.6, "end": 62.0}, {"id": "answer_b", "start": 62.5, "end": 64.0},
                                       {"id": "question", "start": 56.0, "end": 59.9}]}
        before, after = compute_timeline(planned), compute_timeline(tight)
        self.assertAlmostEqual(remap_timestamp(0.1, before, after), 0.0, places=3)
        self.assertAlmostEqual(remap_timestamp(3.0, before, after), 1.4 + 0.5, places=3)
        self.assertAlmostEqual(remap_timestamp(4.0 + 1.0, before, after), 2.9 + 1.0, places=3)

    def test_overlay_mode_clean_talking_head_validation(self):
        plan = _base_plan()
        plan["overlay_mode"] = "clean_talking_head"
        plan["fact_cards"] = []
        plan["end_cta"] = {"enabled": False, "start_s": 17.0, "title": "Unused"}
        plan["caption_y"] = 1350
        plan["privacy_blur"] = {"enabled": False, "regions": []}
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Clean talking-head plan should pass: {res.errors}")
        self.assertEqual(res.summary["overlay_mode"], "clean_talking_head")

        # Top-strip fact card must fail in clean_talking_head mode
        bad_card = copy.deepcopy(plan)
        bad_card["fact_cards"] = [{"t0": 0.0, "t1": 3.0, "top": 282, "headline": "Over head"}]
        res_card = validate_plan(bad_card, Path("."), check_files=False)
        self.assertFalse(res_card.ok)
        self.assertTrue(any("clean_talking_head" in e for e in res_card.errors))

        # Top-strip enabled end_cta must fail in clean_talking_head mode
        bad_cta = copy.deepcopy(plan)
        bad_cta["end_cta"] = {"enabled": True, "start_s": 16.5, "top": 282, "title": "Over head CTA"}
        res_cta = validate_plan(bad_cta, Path("."), check_files=False)
        self.assertFalse(res_cta.ok)
        self.assertTrue(any("clean_talking_head" in e for e in res_cta.errors))

        # Invalid overlay_mode fails
        bad_mode = copy.deepcopy(plan)
        bad_mode["overlay_mode"] = "floating_forehead"
        res_mode = validate_plan(bad_mode, Path("."), check_files=False)
        self.assertFalse(res_mode.ok)
        self.assertTrue(any("overlay_mode" in e for e in res_mode.errors))

    def test_brand_logo_and_end_cta_modes_validation(self):
        plan = _base_plan()
        plan["overlay_mode"] = "clean_talking_head"
        plan["fact_cards"] = []
        plan["end_hold_s"] = 2.0
        plan["shots"][-1] = {"t0": 18.0, "t1": 20.0, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.04}
        plan["captions"] = [{"t0": 0.0, "t1": 18.15, "text": "Last spoken line"}]
        plan["brand_logo"] = {
            "enabled": True,
            "path": "sample-logo.png",
            "position": "top_left",
            "width": 220,
            "top": 120,
            "margin_x": 44,
            "opacity": 0.96,
        }
        plan["end_cta"] = {
            "enabled": True,
            "mode": "end_card",
            "start_s": 18.2,
            "title": "Sample CTA Headline",
            "url": "example.com",
            "logo_path": "sample-wordmark.svg",
        }
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Clean brand_logo + end_card plan should pass: {res.errors}")
        self.assertTrue(res.summary["brand_logo_enabled"])
        self.assertEqual(res.summary["end_cta_mode"], "end_card")

        # A line under the logo is allowed on the dark card only, must say something, and is read for banned words
        def with_line(line, style="dark"):
            lined = copy.deepcopy(plan)
            lined["end_cta"].update({"tagline": line, "style": style})
            return validate_plan(lined, Path("."), check_files=False).errors

        self.assertEqual(with_line("Do the work ==the right way=="), [])
        self.assertTrue(any("end_cta.tagline" in e for e in with_line("Do the work", "light")))
        self.assertTrue(any("end_cta.tagline" in e for e in with_line("==  ==")))
        self.assertTrue(any("end_cta.tagline" in e for e in with_line(["Do the work"])))
        self.assertTrue(any("end_cta.tagline" in e for e in with_line("Call 555-0199-old")))
        self.assertTrue(any("end_cta.tagline" in e for e in with_line("A forbidden\n==phrase==")))

        # The offer may be the largest text of the card, the line under the logo a small one, and the last line plain text
        def with_sizes(style="dark", **more):
            sized = copy.deepcopy(plan)
            sized["end_cta"].update({"tagline": "Do the work", "style": style, **more})
            return validate_plan(sized, Path("."), check_files=False).errors

        self.assertEqual(with_sizes(tagline_size=42, title_size=144, button=False), [])
        for wrong in ({"tagline_size": 12}, {"title_size": 400}, {"title_size": "large"}, {"button": "no"}):
            self.assertTrue(any(f"end_cta.{next(iter(wrong))}" in e for e in with_sizes(**wrong)), wrong)

        # Caption clashing with end_card start_s must fail
        clash = copy.deepcopy(plan)
        clash["captions"][0]["t1"] = 18.8
        res_clash = validate_plan(clash, Path("."), check_files=False)
        self.assertFalse(res_clash.ok)
        self.assertTrue(any("overlaps captions" in e for e in res_clash.errors))

        # lower_pill CTA allowed in clean_talking_head when clear of captions
        low_cta = copy.deepcopy(plan)
        low_cta["end_cta"] = {
            "enabled": True,
            "mode": "lower_pill",
            "start_s": 18.2,
            "top": 1340,
            "title": "Sample CTA Headline",
            "url": "example.com",
        }
        res_low = validate_plan(low_cta, Path("."), check_files=False)
        self.assertTrue(res_low.ok, f"lower_pill CTA should pass: {res_low.errors}")

        # Oversized or low brand_logo over face/forehead must fail
        bad_logo = copy.deepcopy(plan)
        bad_logo["brand_logo"]["top"] = 420
        res_logo = validate_plan(bad_logo, Path("."), check_files=False)
        self.assertFalse(res_logo.ok)
        self.assertTrue(any("brand_logo.top" in e for e in res_logo.errors))

        # QA face_tail_acoustic_s checks trimmed face tail before end_card separately from card hold
        rms_card = np.full(1200, -48.0, dtype=np.float32)
        rms_card[100:961] = -18.0  # speech ends 9.61 s, end_card starts 10.00 s (0.39 s face tail), file ends 12.00 s
        words_card = [{"s": 9.10, "e": 9.50, "w": "done"}]
        ev_card = evaluate_cut_gaps(
            [], words_card, rms_card, floor_db=-48.0, dur_s=12.0,
            min_end_hold_s=0.30, max_end_hold_s=0.65, end_card_start_s=10.0,
        )
        self.assertTrue(ev_card["end_hold_pass"])
        self.assertAlmostEqual(ev_card["face_tail_acoustic_s"], 0.39, places=2)
        self.assertAlmostEqual(ev_card["end_card_duration_s"], 2.0, places=2)

    def test_memory_points_validation_and_remap(self):
        plan = _base_plan()
        plan["overlay_mode"] = "clean_talking_head"
        plan["fact_cards"] = []
        plan["end_hold_s"] = 2.0
        plan["shots"][-1] = {"t0": 18.0, "t1": 20.0, "kind": "end_hold"}
        plan["captions"] = [{"t0": 0.0, "t1": 18.1, "text": "Last line"}]
        plan["caption_y"] = 1480
        plan["caption_scale"] = 0.85
        plan["end_cta"] = {
            "enabled": True,
            "mode": "end_card",
            "start_s": 18.2,
            "title": "Sample CTA",
            "url": "example.com",
        }
        plan["memory_points"] = {
            "enabled": True,
            "layout": "top_band",
            "band_height": 472,
            "video_shift_y": 280,
            "items": [
                {"t0": 1.0, "text": "First key point"},
                {"t0": 5.0, "text": "Second key point"},
                {"t0": 12.0, "text": "Third key point"},
            ],
        }
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Valid memory_points top_band plan should pass: {res.errors}")
        self.assertTrue(res.summary["memory_points_enabled"])
        self.assertEqual(res.summary["memory_points_layout"], "top_band")
        self.assertEqual(res.summary["memory_points_count"], 3)

        # More than 5 points must fail
        too_many = copy.deepcopy(plan)
        too_many["memory_points"]["items"] = [{"t0": float(i), "text": f"Point {i}"} for i in range(6)]
        res_many = validate_plan(too_many, Path("."), check_files=False)
        self.assertFalse(res_many.ok)
        self.assertTrue(any("1 to 5" in e for e in res_many.errors))

        # Out-of-order timestamps must fail
        bad_order = copy.deepcopy(plan)
        bad_order["memory_points"]["items"][1]["t0"] = 0.5
        res_order = validate_plan(bad_order, Path("."), check_files=False)
        self.assertFalse(res_order.ok)
        self.assertTrue(any("out of order" in e for e in res_order.errors))

        # Banned term inside memory_points fails upfront
        bad_term = copy.deepcopy(plan)
        bad_term["memory_points"]["items"][0]["text"] = "Never mention CompetitorBrand"
        res_term = validate_plan(bad_term, Path("."), check_files=False)
        self.assertFalse(res_term.ok)
        self.assertTrue(any("CompetitorBrand" in e for e in res_term.errors))

        # side_stack and overlay_plain layouts also validate cleanly
        side_plan = copy.deepcopy(plan)
        side_plan["caption_y"] = 1350
        side_plan["memory_points"]["layout"] = "side_stack"
        side_plan["memory_points"]["side"] = "left"
        res_side = validate_plan(side_plan, Path("."), check_files=False)
        self.assertTrue(res_side.ok, f"Valid side_stack plan should pass: {res_side.errors}")

        plain_plan = copy.deepcopy(plan)
        plain_plan["caption_y"] = 1350
        plain_plan["memory_points"] = {
            "enabled": True,
            "layout": "overlay_plain",
            "top": 166,
            "font_size": 28,
            "line_height": 36,
            "bullet_style": "number",
            "muted_opacity": 0.72,
            "items": plan["memory_points"]["items"],
        }
        res_plain = validate_plan(plain_plan, Path("."), check_files=False)
        self.assertTrue(res_plain.ok, f"Valid overlay_plain plan should pass: {res_plain.errors}")
        self.assertEqual(res_plain.summary["memory_points_layout"], "overlay_plain")

        bad_bstyle = copy.deepcopy(plain_plan)
        bad_bstyle["memory_points"]["bullet_style"] = "star"
        res_bstyle = validate_plan(bad_bstyle, Path("."), check_files=False)
        self.assertFalse(res_bstyle.ok)
        self.assertTrue(any("bullet_style" in e for e in res_bstyle.errors))

        # Timeline remapping preserves and shifts memory_points items cleanly
        orig_tl = compute_timeline(plan)
        tight_pieces = [
            {"id": "p1", "start": 0.5, "end": 9.5, "frames": 270},
            {"id": "p2", "start": 12.0, "end": 19.0, "frames": 210},
        ]
        tmp_p = dict(plan)
        tmp_p["pieces"] = tight_pieces
        new_tl = compute_timeline(tmp_p)
        remapped = remap_plan_to_timeline(plan, orig_tl, new_tl, tight_pieces)
        self.assertEqual(len(remapped["memory_points"]["items"]), 3)
        self.assertAlmostEqual(remapped["memory_points"]["items"][2]["t0"], 11.0, places=2)

    def test_clean_text_caption_emphasis_and_safe_area_qa(self):
        plan = _base_plan()
        plan["overlay_mode"] = "clean_talking_head"
        plan["fact_cards"] = []
        plan["end_cta"] = None
        plan["caption_y"] = 1365
        plan["caption_style"] = "clean_text"
        plan["caption_emphasis_scale"] = 1.22
        plan["caption_animation"] = "calm"
        plan["captions"] = [
            {"t0": 0.0, "t1": 2.0, "text": "only ==two spoons==."},
            {"t0": 2.0, "t1": 4.0, "text": "and then ==wait a bit==."},
        ]
        plan["qa"] = {
            "safe_area": {
                "enabled": True,
                "top_px": 220,
                "bottom_px": 380,
                "right_px": 130,
                "left_px": 40,
            }
        }
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Clean captions + safe area plan should pass: {res.errors}")

        sa_ok = evaluate_safe_area(plan, width=1080, height=1920)
        self.assertTrue(sa_ok["passed"], f"Safe area violations: {sa_ok['violations']}")
        self.assertLessEqual(sa_ok["caption_bounds"]["max_x1"], 1080 - 130)
        self.assertLessEqual(sa_ok["caption_bounds"]["max_y1"], 1920 - 380)

        # Oversized caption violating right 130px safe margin must FAIL QA gate
        bad_wide = copy.deepcopy(plan)
        bad_wide["captions"] = [{"t0": 0.0, "t1": 2.0, "text": "This overly wide caption line ==overflows right margin=="}]
        bad_wide["caption_scale"] = 1.25
        bad_wide["caption_emphasis_scale"] = 1.4
        sa_wide = evaluate_safe_area(bad_wide, width=1080, height=1920)
        self.assertFalse(sa_wide["passed"])
        self.assertTrue(any("right" in v for v in sa_wide["violations"]))

        # Caption entering bottom 380px zone must FAIL QA gate
        bad_low = copy.deepcopy(plan)
        bad_low["caption_y"] = 1520
        sa_low = evaluate_safe_area(bad_low, width=1080, height=1920)
        self.assertFalse(sa_low["passed"])
        self.assertTrue(any("bottom" in v for v in sa_low["violations"]))

        # Invalid caption_style or emphasis scale fails upfront validation
        bad_style = copy.deepcopy(plan)
        bad_style["caption_style"] = "neon_box"
        self.assertFalse(validate_plan(bad_style, Path("."), check_files=False).ok)
        bad_em = copy.deepcopy(plan)
        bad_em["caption_emphasis_scale"] = 2.5
        self.assertFalse(validate_plan(bad_em, Path("."), check_files=False).ok)

    def test_memory_points_eyes_and_mouth_clearance_and_broll_focus(self):
        plan = _base_plan()
        plan["overlay_mode"] = "clean_talking_head"
        plan["fact_cards"] = []
        plan["end_cta"] = {"enabled": False}
        plan["caption_y"] = 1365
        plan["caption_style"] = "clean_text"
        plan["caption_weight"] = 800
        plan["broll"].append(
            {"id": "desk", "path": "desk.mov", "speed": 1.0, "start_s": 5.0, "max_in_s": 4.0, "focus_x": 0.35, "focus_y": 0.5}
        )
        plan["memory_points"] = {
            "enabled": True,
            "layout": "overlay_plain",
            "top": 262,
            "margin_x": 44,
            "right_safe_margin": 140,
            "font_size": 24,
            "line_height": 28,
            "bullet_style": "number",
            "accent_numbers": True,
            "muted_opacity": 0.84,
            "items": [
                {"t0": 0.5, "text": "Point one"},
                {"t0": 1.5, "text": "Point two"},
                {"t0": 2.5, "text": "Point three"},
                {"t0": 3.5, "text": "Point four"},
                {"t0": 4.5, "text": "Point five"},
            ],
        }
        plan["qa"] = {
            "safe_area": {
                "enabled": True,
                "top_px": 220,
                "bottom_px": 380,
                "right_px": 130,
                "left_px": 40,
                "face_clearance": {
                    "enabled": True,
                    "eyebrow_y_min_px": 414,
                    "min_eyebrow_gap_px": 10,
                    "mouth_y_min_px": 940,
                    "mouth_y_max_px": 1120,
                    "min_mouth_gap_px": 40,
                },
            }
        }
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Expected valid plan with face_clearance & broll focus, got: {res.errors}")

        # Passing clearance: list ends at 262 + 5*28 = 402 -> 12px above eyebrow 414; caption 1365 -> 245px below mouth 1120
        sa_ok = evaluate_safe_area(plan, width=1080, height=1920)
        self.assertTrue(sa_ok["passed"], f"Expected safe_area + face_clearance pass, got: {sa_ok['violations']}")
        self.assertEqual(sa_ok["memory_points_bounds"]["y1"], 402)
        self.assertEqual(sa_ok["face_clearance"]["eyebrow_gap_px"], 12)
        self.assertEqual(sa_ok["face_clearance"]["mouth_gap_px"], 245)

        # Too tall list encroaching on eyebrows MUST FAIL face_clearance
        bad_brow = copy.deepcopy(plan)
        bad_brow["memory_points"]["line_height"] = 36  # 262 + 5*36 = 442 > 414
        sa_brow = evaluate_safe_area(bad_brow, width=1080, height=1920)
        self.assertFalse(sa_brow["passed"])
        self.assertFalse(sa_brow["face_clearance"]["passed"])
        self.assertTrue(any("eyebrow_y_min_px" in v for v in sa_brow["face_clearance"]["violations"]))

        # Captions encroaching on mouth MUST FAIL face_clearance
        bad_mouth = copy.deepcopy(plan)
        bad_mouth["qa"]["safe_area"]["face_clearance"]["mouth_y_max_px"] = 1350  # 1365 - 1350 = 15 < 40
        sa_mouth = evaluate_safe_area(bad_mouth, width=1080, height=1920)
        self.assertFalse(sa_mouth["passed"])
        self.assertFalse(sa_mouth["face_clearance"]["passed"])
        self.assertTrue(any("mouth_y_max_px" in v for v in sa_mouth["face_clearance"]["violations"]))

        # Out-of-bounds broll focus_x or invalid caption_weight MUST FAIL schema validation
        bad_fx = copy.deepcopy(plan)
        bad_fx["broll"][-1]["focus_x"] = 1.5
        self.assertFalse(validate_plan(bad_fx, Path("."), check_files=False).ok)
        bad_cw = copy.deepcopy(plan)
        bad_cw["caption_weight"] = 400
        self.assertFalse(validate_plan(bad_cw, Path("."), check_files=False).ok)


class TestCutGapFreezeAndEnvCompat(unittest.TestCase):
    def test_cut_gap_pass_and_fail_thresholds(self):
        rms = np.full(2000, -48.0, dtype=np.float32)
        rms[950:980] = -20.0
        rms[1008:1840] = -20.0
        words = [
            {"s": 9.40, "e": 9.80, "w": "filter"},
            {"s": 10.08, "e": 10.50, "w": "next"},
            {"s": 18.10, "e": 18.40, "w": "morning"},
        ]
        res_pass = evaluate_cut_gaps([10.0], words, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertTrue(res_pass["all_cuts_pass"])
        self.assertTrue(res_pass["all_silences_pass"])
        self.assertEqual(res_pass["cuts"][0]["whisper_gap_ms"], 200)
        self.assertEqual(res_pass["cuts"][0]["acoustic_pre_gap_ms"], 200)
        self.assertEqual(res_pass["cuts"][0]["acoustic_post_gap_ms"], 80)
        self.assertEqual(res_pass["cuts"][0]["acoustic_total_gap_ms"], 280)
        self.assertTrue(res_pass["end_hold_pass"])
        self.assertAlmostEqual(res_pass["end_tail_whisper_s"], 1.6, places=2)

        words_clipped = copy.deepcopy(words)
        words_clipped[0]["e"] = 9.94
        stretched = evaluate_cut_gaps([10.0], words_clipped, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertFalse(stretched["cuts"][0]["clipped"], "200 ms of real quiet: Whisper only stretched the word")
        rms_close = rms.copy()
        rms_close[950:991] = -20.0  # 90 ms of quiet: too little to overrule Whisper
        res_fail = evaluate_cut_gaps([10.0], words_clipped, rms_close, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertFalse(res_fail["all_cuts_pass"])
        self.assertTrue(res_fail["cuts"][0]["clipped"])
        self.assertEqual(res_fail["cuts"][0]["whisper_gap_ms"], 60)

        words_short_end = copy.deepcopy(words)
        words_short_end[-1]["e"] = 19.80
        res_end_fail = evaluate_cut_gaps([10.0], words_short_end, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertFalse(res_end_fail["end_hold_pass"])

    def test_dead_air_ceiling_and_internal_silence_fail(self):
        # 420 ms dead air across cut (220 pre + 200 post) must FAIL max_cut_gap_ms=350
        rms = np.full(2000, -48.0, dtype=np.float32)
        rms[500:978] = -18.0
        rms[1020:1840] = -18.0
        words = [
            {"s": 9.40, "e": 9.78, "w": "done"},
            {"s": 10.20, "e": 10.60, "w": "next"},
            {"s": 18.00, "e": 18.40, "w": "end"},
        ]
        res_dead = evaluate_cut_gaps([10.0], words, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, max_cut_gap_ms=350)
        self.assertFalse(res_dead["all_cuts_pass"])
        self.assertFalse(res_dead["all_cuts_no_dead_air"])
        self.assertTrue(res_dead["cuts"][0]["dead_air_excess"])
        self.assertEqual(res_dead["cuts"][0]["acoustic_total_gap_ms"], 420)
        self.assertEqual(res_dead["longest_silence_ms"], 420)

        # Clipped incoming onset (loud speech right at cut t=10.00) must FAIL
        rms_clip_in = np.full(2000, -48.0, dtype=np.float32)
        rms_clip_in[940:982] = -18.0
        rms_clip_in[1000:1840] = -18.0
        words_in = [
            {"s": 9.40, "e": 9.82, "w": "done"},
            {"s": 10.00, "e": 10.40, "w": "cut"},
            {"s": 18.00, "e": 18.40, "w": "end"},
        ]
        res_in = evaluate_cut_gaps([10.0], words_in, rms_clip_in, floor_db=-48.0, dur_s=20.0)
        self.assertFalse(res_in["all_cuts_pass"])
        self.assertTrue(res_in["cuts"][0]["clipped"])

        # Clean 230ms cut BUT a 520ms internal teleprompter pause inside a kept piece -> silences gate FAILS
        rms_int = np.full(2000, -48.0, dtype=np.float32)
        rms_int[200:400] = -18.0
        rms_int[452:984] = -18.0  # 520ms silence at 4.00..4.52s
        rms_int[1007:1840] = -18.0  # 230ms clean cut at 10.00s
        words_int = [
            {"s": 9.40, "e": 9.84, "w": "done"},
            {"s": 10.07, "e": 10.40, "w": "next"},
            {"s": 18.00, "e": 18.40, "w": "end"},
        ]
        res_int = evaluate_cut_gaps([10.0], words_int, rms_int, floor_db=-48.0, dur_s=20.0, max_cut_gap_ms=350, max_silence_ms=350)
        self.assertTrue(res_int["all_cuts_pass"])
        self.assertFalse(res_int["all_silences_pass"])
        self.assertEqual(res_int["longest_silence_ms"], 520)
        self.assertEqual(res_int["longest_silence_window_s"], [4.0, 4.52])

    def test_whisper_post_cut_word_never_counted_as_pre_cut(self):
        rms = np.full(2000, -48.0, dtype=np.float32)
        rms[950:978] = -20.0
        rms[1006:1840] = -20.0
        words_smear = [
            {"s": 9.50, "e": 9.78, "w": "done"},
            {"s": 9.78, "e": 10.18, "w": "next"},
            {"s": 18.00, "e": 18.40, "w": "end"},
        ]
        res = evaluate_cut_gaps([10.0], words_smear, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertTrue(res["all_cuts_pass"])
        self.assertEqual(res["cuts"][0]["last_word"], "done")
        self.assertEqual(res["cuts"][0]["next_word"], "next")
        self.assertEqual(res["cuts"][0]["whisper_gap_ms"], 220)

    def test_waveform_pause_tightening_and_timeline_remap(self):
        # 20s recording at 10ms RMS steps, floor = -49 dB
        rms = np.full(2000, -49.0, dtype=np.float32)
        # Detached breath inhale at 0.80..0.95s (-32 dB) must be ignored
        rms[80:95] = -32.0
        # Piece 1 (0.50..8.50s): speech A at 1.40..3.40s, 700ms internal gap, speech B at 4.10..7.50s
        rms[140:340] = -14.0
        rms[410:750] = -14.0
        # Piece 2 (10.00..15.00s): speech C at 10.60..14.10s
        rms[1060:1410] = -14.0

        mask, core_db, edge_db = detect_speech_mask(rms, -49.0)
        self.assertFalse(bool(mask[85]), "Detached quiet breath inhale should not trigger speech mask")
        self.assertTrue(bool(mask[200]))

        pieces = [
            {"id": "p1", "start": 0.50, "end": 8.50},
            {"id": "p2", "start": 10.00, "end": 15.00},
        ]
        tight, rep = tighten_pieces_from_waveform(
            pieces, rms, floor_db=-49.0, fps=30,
            config={"target_tail_ms": 150, "target_lead_ms": 70, "max_internal_silence_ms": 300},
        )
        # Piece 1 must split into 2 sub-pieces, total 3 pieces
        self.assertEqual(len(tight), 3)
        self.assertEqual([p["id"] for p in tight], ["p1_a", "p1_b", "p2"])
        self.assertEqual(len(rep[0]["internal_pauses_split"]), 1)
        self.assertEqual(rep[0]["internal_pauses_split"][0]["duration_ms"], 700)

        # Verify each tightened join lands in 160..260 ms beat
        # Join 1 (p1_a -> p1_b): p1_a tail after 3.40 + p1_b lead before 4.10
        j1_tail_ms = round((tight[0]["end"] - 3.40) * 1000)
        j1_lead_ms = round((4.10 - tight[1]["start"]) * 1000)
        self.assertTrue(145 <= j1_tail_ms <= 190, f"Unexpected j1 tail {j1_tail_ms}")
        self.assertTrue(60 <= j1_lead_ms <= 85, f"Unexpected j1 lead {j1_lead_ms}")
        self.assertTrue(160 <= j1_tail_ms + j1_lead_ms <= 265)

        # Verify timeline remapping keeps shots contiguous and captions synced
        plan = _base_plan()
        plan["pieces"] = pieces
        plan["shots"] = [
            {"t0": 0.0, "t1": 8.0, "kind": "talking", "scaleFrom": 1.0, "scaleTo": 1.04},
            {"t0": 8.0, "t1": 13.0, "kind": "talking", "scaleFrom": 1.04, "scaleTo": 1.06},
            {"t0": 13.0, "t1": 14.0, "kind": "end_hold", "scaleFrom": 1.06, "scaleTo": 1.08},
        ]
        plan["captions"] = [
            {"t0": 1.0, "t1": 2.8, "text": "First clause"},
            {"t0": 3.7, "t1": 6.8, "text": "Second clause"},
            {"t0": 8.7, "t1": 12.0, "text": "Third clause"},
        ]
        orig_tl = compute_timeline(plan)
        tmp_plan = dict(plan)
        tmp_plan["pieces"] = tight
        new_tl = compute_timeline(tmp_plan)
        remapped = remap_plan_to_timeline(plan, orig_tl, new_tl, tight)
        self.assertAlmostEqual(remapped["shots"][0]["t0"], 0.0, places=3)
        self.assertAlmostEqual(remapped["shots"][-1]["t1"], new_tl["total_seconds"], places=3)
        self.assertEqual(len(remapped["captions"]), 3)
        self.assertLess(remapped["captions"][1]["t0"], 3.7)

    def test_short_end_hold_plan_setting_and_qa_bounds(self):
        plan = _base_plan()
        plan["end_hold_s"] = 0.20
        plan["source"]["pause_tightening"] = {"enabled": True, "last_tail_ms": 160}
        plan["shots"][-1] = {"t0": 18.0, "t1": 18.2, "kind": "end_hold", "scaleFrom": 1.05, "scaleTo": 1.07}
        plan["qa"] = {"min_end_hold_s": 0.30, "max_end_hold_s": 0.65}
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, f"Short end_hold plan should validate cleanly: {res.errors}")
        self.assertEqual([w for w in res.warnings if "end_hold" in w], [])
        tmap = compute_timeline(plan)
        self.assertEqual(tmap["end_hold_frames"], 6)
        self.assertAlmostEqual(tmap["end_hold_s"], 0.2, places=3)

        # QA pass on ~0.4 s acoustic tail (0.5 s Whisper), fail on 1.5 s tail or clipped final word
        rms_ok = np.full(1000, -48.0, dtype=np.float32)
        rms_ok[100:961] = -18.0  # speech ends at 9.61 s -> 0.39 s acoustic tail
        words_ok = [{"s": 9.10, "e": 9.50, "w": "done"}]
        ev_ok = evaluate_cut_gaps([], words_ok, rms_ok, floor_db=-48.0, dur_s=10.0, min_end_hold_s=0.30, max_end_hold_s=0.65)
        self.assertTrue(ev_ok["end_hold_pass"])
        self.assertAlmostEqual(ev_ok["end_tail_acoustic_s"], 0.39, places=2)

        rms_long = np.full(1000, -48.0, dtype=np.float32)
        rms_long[100:850] = -18.0  # 1.50 s tail exceeds max_end_hold_s=0.65
        words_long = [{"s": 8.00, "e": 8.40, "w": "done"}]
        ev_long = evaluate_cut_gaps([], words_long, rms_long, floor_db=-48.0, dur_s=10.0, min_end_hold_s=0.30, max_end_hold_s=0.65)
        self.assertFalse(ev_long["end_hold_pass"])

        rms_clip = np.full(1000, -48.0, dtype=np.float32)
        rms_clip[100:995] = -18.0  # 0.05 s acoustic tail -> clipped final word
        words_clip = [{"s": 9.10, "e": 9.50, "w": "done"}]
        ev_clip = evaluate_cut_gaps([], words_clip, rms_clip, floor_db=-48.0, dur_s=10.0, min_end_hold_s=0.30, max_end_hold_s=0.65)
        self.assertFalse(ev_clip["end_hold_pass"])

    def test_filter_hallucinated_silence_words_drops_tail_phantoms(self):
        rms = np.full(1000, -48.0, dtype=np.float32)
        rms[100:800] = -16.0
        words = [
            {"s": 1.0, "e": 1.4, "w": "hello"},
            {"s": 7.5, "e": 7.95, "w": "world"},
            {"s": 8.05, "e": 9.8, "w": "phantom_silence_word"},
            {"s": 9.8, "e": 9.8, "w": "phantom_zero_len"},
        ]
        kept = filter_hallucinated_silence_words(words, rms, floor_db=-48.0)
        self.assertEqual([w["w"] for w in kept], ["hello", "world"])

    def test_equal_power_crossfade_zero_drift_and_smooth_join(self):
        sr = 48000
        xf = 960  # 20ms
        pre_h = xf // 2
        post_h = xf - pre_h
        # 3 segments with nominal 4800 samples each (100ms) + symmetric handles
        rng = np.random.default_rng(42)
        s1 = np.full(4800 + post_h, 0.25, dtype=np.float32)
        s2 = np.full(4800 + pre_h + post_h, 0.25, dtype=np.float32)
        s3 = np.full(4800 + pre_h, 0.25, dtype=np.float32)
        joined = crossfade_pcm_segments([s1, s2, s3], crossfade_samples=xf, edge_fade_samples=0)
        # Exact 0-sample drift: 3 * 4800 = 14400
        self.assertEqual(len(joined), 14400)
        # Verify no sharp click / sample jump at join 1 (index ~4800)
        diffs = np.abs(np.diff(joined[4300:5300]))
        self.assertLess(float(np.max(diffs)), 0.005)

        # Uncorrelated noise keeps constant RMS across equal-power crossfade
        n1 = rng.normal(0.0, 0.1, 4800 + post_h).astype(np.float32)
        n2 = rng.normal(0.0, 0.1, 4800 + pre_h).astype(np.float32)
        jn = crossfade_pcm_segments([n1, n2], crossfade_samples=xf, edge_fade_samples=0)
        self.assertEqual(len(jn), 9600)
        rms_mid = float(np.sqrt(np.mean(jn[4800 - pre_h : 4800 + post_h] ** 2)))
        self.assertTrue(0.08 <= rms_mid <= 0.12, f"Unexpected crossfade noise RMS {rms_mid}")

    def test_a_noisy_tail_is_brought_down_before_the_join(self):
        said = np.ones(1000, dtype=np.float32)
        faded = fade_tail(said, fade_samples=400, handle_samples=100)
        self.assertTrue(np.all(faded[:500] == 1.0), "the words stay as they were recorded")
        self.assertTrue(np.all(np.diff(faded[500:900]) <= 0))
        self.assertTrue(np.allclose(faded[899:], 0.25, atol=0.01))
        self.assertTrue(np.all(said == 1.0), "the piece handed in is not changed")
        self.assertTrue(np.array_equal(fade_tail(said, 0, 100), said))

    def test_tail_fade_is_kept_checked_and_only_used_where_asked(self):
        plan = _base_plan()
        self.assertTrue(all(p["tail_fade_ms"] == 0 for p in compute_timeline(plan)["pieces"]))
        first, *rest = plan["pieces"]
        asked = {**plan, "pieces": [{**first, "tail_fade_ms": 150}, *rest]}
        self.assertEqual([p["tail_fade_ms"] for p in compute_timeline(asked)["pieces"]][0], 150)
        self.assertTrue(validate_plan(asked, Path("."), check_files=False).ok)
        for wrong in (-1, 400, "long"):
            bad = {**plan, "pieces": [{**first, "tail_fade_ms": wrong}, *rest]}
            self.assertTrue(any("tail_fade_ms" in e for e in validate_plan(bad, Path("."), check_files=False).errors), wrong)

    def test_a_split_line_fades_only_at_its_very_end(self):
        rms = np.full(1000, -49.0, dtype=np.float32)
        rms[140:340] = rms[410:750] = -14.0
        tight, _ = tighten_pieces_from_waveform([{"id": "p1", "start": 0.5, "end": 8.5, "tail_fade_ms": 150}], rms, floor_db=-49.0, fps=30)
        self.assertEqual([p.get("tail_fade_ms", 0) for p in tight], [0, 150])

    def test_a_pause_that_is_meant_stays_in_the_cut(self):
        rms = np.full(1000, -49.0, dtype=np.float32)
        rms[140:340] = rms[410:600] = -14.0
        rms[760:900] = -14.0
        pieces = [{"id": "p1", "start": 1.0, "end": 7.2, "beat_ms": 800}, {"id": "p2", "start": 7.4, "end": 9.4}]
        tight, _ = tighten_pieces_from_waveform(pieces, rms, floor_db=-49.0, fps=30)
        self.assertEqual([p.get("beat_ms", 0) for p in tight], [0, 800, 0], "only the end of the line keeps the pause")
        self.assertAlmostEqual(tight[1]["end"] - 6.0, 0.95, delta=0.04)
        self.assertAlmostEqual(tight[0]["end"] - 3.4, 0.15, delta=0.04)
        short, _ = tighten_pieces_from_waveform([{**pieces[0], "end": 6.4}, pieces[1]], rms, floor_db=-49.0, fps=30)
        self.assertLessEqual(short[1]["end"], 6.4 + 1 / 30, "never past the end of the piece")

    def test_a_small_noise_in_a_pause_that_is_meant_does_not_cut_it_short(self):
        rms = np.full(1000, -49.0, dtype=np.float32)
        rms[140:340] = rms[410:600] = rms[760:900] = -14.0
        rms[645:665] = -20.0  # half a second after his last word something clicks
        pieces = [{"id": "p1", "start": 1.0, "end": 6.95, "beat_ms": 800}, {"id": "p2", "start": 7.4, "end": 9.4}]
        tight, _ = tighten_pieces_from_waveform(pieces, rms, floor_db=-49.0, fps=30)
        self.assertEqual([p.get("beat_ms", 0) for p in tight], [0, 800, 0])
        self.assertAlmostEqual(tight[1]["end"] - 6.0, 0.95, delta=0.04)

    def test_a_pause_that_is_meant_is_checked_and_kept_in_the_timeline(self):
        plan = _base_plan()
        first, *rest = plan["pieces"]
        asked = {**plan, "pieces": [{**first, "beat_ms": 700}, *rest]}
        self.assertEqual([p["beat_ms"] for p in compute_timeline(asked)["pieces"]], [700, *([0] * len(rest))])
        self.assertTrue(validate_plan(asked, Path("."), check_files=False).ok)
        for wrong in (-1, 5000, "long", True):
            bad = {**plan, "pieces": [{**first, "beat_ms": wrong}, *rest]}
            self.assertTrue(any("beat_ms" in e for e in validate_plan(bad, Path("."), check_files=False).errors), wrong)

    def test_only_the_pause_that_is_meant_may_be_long(self):
        rms = np.full(900, -49.0, dtype=np.float32)
        rms[10:200] = rms[300:500] = rms[600:800] = -14.0
        words = [{"s": 0.1, "e": 2.0, "w": "one"}, {"s": 3.0, "e": 5.0, "w": "two"}, {"s": 6.0, "e": 8.0, "w": "three"}]
        cuts = [2.93, 5.93]
        strict = evaluate_cut_gaps(cuts, words, rms, -49.0, 9.0)
        self.assertFalse(strict["all_cuts_no_dead_air"] or strict["all_silences_pass"])
        one = evaluate_cut_gaps(cuts, words, rms, -49.0, 9.0, beats=[(2.93, 800)])
        self.assertEqual([c["pass"] for c in one["cuts"]], [True, False])
        self.assertEqual([s["start_s"] for s in one["silences_over_max"]], [5.0])
        both = evaluate_cut_gaps(cuts, words, rms, -49.0, 9.0, beats=[(2.93, 800), (5.93, 800)])
        self.assertTrue(both["all_cuts_pass"] and both["all_silences_pass"])

    def test_a_slip_is_cut_out_inside_a_sentence(self):
        rms = np.full(1000, -54.0, dtype=np.float32)
        rms[100:900] = -18.0  # one breath; at 5.07 s and 5.33 s the sound dips between two words
        rms[505:509] = rms[532:535] = -36.0
        pieces = [{"id": "p1", "start": 0.9, "end": 5.075, "runs_on": True}, {"id": "p2", "start": 5.335, "end": 9.4}]
        tight, _ = tighten_pieces_from_waveform(pieces, rms, floor_db=-54.0, fps=30)
        self.assertAlmostEqual(tight[0]["end"], 5.075, places=4)
        self.assertAlmostEqual(tight[1]["start"], 5.335, places=4)
        self.assertAlmostEqual((tight[0]["end"] - tight[0]["start"]) * 30, tight[0]["frames"], places=3)
        self.assertTrue(0.03 <= 1.0 - tight[0]["start"] <= 0.08, "his first word is not touched")
        split = [*rms[:300], *([-54.0] * 60), *rms[360:]]
        parts, _ = tighten_pieces_from_waveform(pieces, np.array(split, dtype=np.float32), floor_db=-54.0, fps=30)
        self.assertEqual([p.get("runs_on", False) for p in parts], [False, True, False], "only its very end runs on")

    def test_a_join_that_runs_on_has_no_pause_but_must_lie_in_a_dip(self):
        rms = np.full(900, -54.0, dtype=np.float32)
        rms[10:800] = -18.0
        words = [{"s": 0.1, "e": 2.98, "w": "slowly"}, {"s": 3.02, "e": 8.0, "w": "pour"}]
        loud = evaluate_cut_gaps([3.0], words, rms, -54.0, 9.0, run_ons=[3.0])
        self.assertTrue(loud["cuts"][0]["clipped"], "a cut through a vowel is heard")
        rms[299:301] = -27.0  # two words of one breath: the dip between them lasts only 0.02 s
        self.assertTrue(evaluate_cut_gaps([3.0], words, rms, -54.0, 9.0, run_ons=[3.0])["all_cuts_pass"])
        self.assertTrue(evaluate_cut_gaps([3.1], words, rms, -54.0, 9.0, run_ons=[3.1])["cuts"][0]["clipped"], "a tenth of a second beside it")
        self.assertFalse(evaluate_cut_gaps([3.0], words, rms, -54.0, 9.0)["all_cuts_pass"], "every other join keeps its pause")

    def test_running_on_is_checked_and_kept_in_the_timeline(self):
        plan = _base_plan()
        first, second, *rest = plan["pieces"] if len(plan["pieces"]) > 1 else [plan["pieces"][0], {"id": "extra", "start": 1.0, "end": 2.0}]
        asked = {**plan, "pieces": [{**first, "runs_on": True}, second, *rest]}
        self.assertEqual([p["runs_on"] for p in compute_timeline(asked)["pieces"]][:2], [True, False])
        self.assertFalse(any("runs_on" in e for e in validate_plan(asked, Path("."), check_files=False).errors))
        for bad in ([{**first, "runs_on": "yes"}, second], [{**first, "runs_on": True, "beat_ms": 300}, second], [first, {**second, "runs_on": True}]):
            self.assertTrue(any("runs_on" in e for e in validate_plan({**plan, "pieces": bad}, Path("."), check_files=False).errors))

    def test_banned_terms_transcript_check(self):
        counts = check_banned_terms_text(
            "We never recommend CompetitorBrand or forbidden phrase here. Call 555 010 0199.",
            ["competitorbrand", "OtherBrand", "Forbidden Phrase", "555-0199-old"],
        )
        self.assertEqual(counts["competitorbrand"], 1)
        self.assertEqual(counts["OtherBrand"], 0)
        self.assertEqual(counts["Forbidden Phrase"], 1)
        self.assertEqual(counts["555-0199-old"], 0)

    def test_faststart_box_parser(self):
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good.mp4"
            good.write_bytes(
                struct.pack(">I4s", 16, b"ftyp") + b"\x00" * 8
                + struct.pack(">I4s", 12, b"moov") + b"\x00" * 4
                + struct.pack(">I4s", 12, b"mdat") + b"\x00" * 4
            )
            self.assertTrue(check_faststart_moov_first(good))

            bad = Path(td) / "bad.mp4"
            bad.write_bytes(
                struct.pack(">I4s", 16, b"ftyp") + b"\x00" * 8
                + struct.pack(">I4s", 12, b"mdat") + b"\x00" * 4
                + struct.pack(">I4s", 12, b"moov") + b"\x00" * 4
            )
            self.assertFalse(check_faststart_moov_first(bad))

    def test_atomic_immutable_freeze_behavior(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "final.mp4"
            src.write_bytes(b"fake-mp4-bytes-v1")
            freeze_dir = td_p / "frozen"

            out = freeze_mp4_atomic(src, freeze_dir, "sample")
            self.assertTrue(out.is_file())
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o444)
            # No leftover temp files
            self.assertEqual(list(freeze_dir.iterdir()), [out])

            # Same content -> idempotent, untouched inode
            ino_before = out.stat().st_ino
            out2 = freeze_mp4_atomic(src, freeze_dir, "sample")
            self.assertEqual(out2, out)
            self.assertEqual(out2.stat().st_ino, ino_before)

            # Pre-existing target file with different bytes (prefix collision or tampered file) -> MUST REFUSE
            src_v2 = td_p / "final_v2.mp4"
            src_v2.write_bytes(b"different-bytes-v2")
            sha_v2 = hashlib.sha256(b"different-bytes-v2").hexdigest()
            colliding_target = freeze_dir / f"sample-{sha_v2[:8]}.mp4"
            colliding_target.write_bytes(b"existing-frozen-bytes")
            os.chmod(colliding_target, 0o444)
            with self.assertRaises(FileExistsError):
                freeze_mp4_atomic(src_v2, freeze_dir, "sample")
            self.assertEqual(colliding_target.read_bytes(), b"existing-frozen-bytes")
            self.assertEqual(stat.S_IMODE(colliding_target.stat().st_mode), 0o444)

    def test_remotion_workspace_cleans_broken_symlink_before_clone(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            fake_nm = td_p / "fake_nm"
            (fake_nm / ".bin").mkdir(parents=True)
            (fake_nm / ".bin" / "remotion").write_text("#!/bin/sh\n", encoding="utf-8")
            (fake_nm / "remotion").mkdir()

            workdir = td_p / "work"
            (workdir / "reel").mkdir(parents=True)
            broken_link = workdir / "reel" / "node_modules"
            os.symlink(td_p / "does_not_exist", broken_link)
            self.assertTrue(broken_link.is_symlink())

            with mock.patch.dict(os.environ, {"RAW_TO_REEL_NODE_MODULES": str(fake_nm)}):
                reel_dir = prepare_remotion_workspace(workdir)
                self.assertTrue((reel_dir / "node_modules" / ".bin" / "remotion").exists())

    def test_whisper_opt_in_download_flag_and_error_message(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD", None)
            self.assertTrue(whisper_local_files_only())

        with mock.patch.dict(os.environ, {"RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD": "1"}):
            self.assertFalse(whisper_local_files_only())

        fake_fw = types.ModuleType("faster_whisper")
        fake_fw.WhisperModel = mock.MagicMock(side_effect=RuntimeError("missing cache"))
        with mock.patch.dict(os.environ, {"RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD": "0"}):
            with mock.patch.dict(sys.modules, {"faster_whisper": fake_fw}):
                with self.assertRaises(RuntimeError) as ctx:
                    load_whisper_model("large-v3")
                self.assertIn("RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1", str(ctx.exception))

    def test_privacy_blur_zone_and_normconv_no_fg_bleed(self):
        mask, y0, y1 = make_zone_mask(1080, 1920, [{"x0": 0, "y0": 860, "x1": 480, "y1": 1080, "feather": 40}])
        self.assertEqual(mask.shape, (1920, 1080))
        self.assertGreater(mask[970, 200], 0.99)
        self.assertLess(mask[100, 900], 0.01)
        self.assertTrue(y0 < 860 and y1 > 1080)

        bh, w = 160, 320
        rgb = np.zeros((bh, w, 3), dtype=np.uint8)
        rgb[:, :, 2] = 200
        bg = np.ones((bh, w), dtype=np.float32)
        rgb[:, 100:220, :] = [255, 0, 0]
        bg[:, 100:220] = 0.0
        blurred = blur_band_normconv(rgb, bg, blur_radius=3.5, downsample=4)
        self.assertLess(float(blurred[80, 92, 0]), 5.0)
        self.assertGreater(float(blurred[80, 92, 2]), 180.0)

    def test_the_blur_can_be_used_on_his_own_picture_too(self):
        # an import inside the function once hid the one at the top, and every blur of the main picture failed
        self.assertNotIn("run_privacy_blur", spine.build_and_render.__code__.co_varnames)

    def test_broll_blur_regions_schema_validation(self):
        plan = _base_plan()
        plan["broll"][0]["blur_regions"] = [
            {"x": 0, "y": 0, "w": 1080, "h": 600, "sigma": 28},
        ]
        res = validate_plan(plan, Path("."), check_files=False)
        self.assertTrue(res.ok, res.errors)

        bad_plan = copy.deepcopy(plan)
        bad_plan["broll"][0]["blur_regions"] = [
            {"x": -10, "y": 0, "w": 100, "h": 100},
            {"x": 0, "y": 0, "w": 100, "h": 100, "sigma": 120.0},
        ]
        bad_res = validate_plan(bad_plan, Path("."), check_files=False)
        self.assertFalse(bad_res.ok)
        self.assertTrue(any("invalid rect" in e for e in bad_res.errors))
        self.assertTrue(any("sigma=" in e for e in bad_res.errors))

        pb_plan = _base_plan()
        pb_plan["broll"][0]["privacy_blur"] = {
            "enabled": True,
            "blur_radius": 5.0,
            "regions": [{"x0": 0, "y0": 0, "x1": 1080, "y1": 800, "feather": 24}],
        }
        pb_res = validate_plan(pb_plan, Path("."), check_files=False)
        self.assertTrue(pb_res.ok, pb_res.errors)

        pb_bad = copy.deepcopy(pb_plan)
        pb_bad["broll"][0]["privacy_blur"]["regions"] = [{"x0": 0, "y0": 0, "x1": 2000, "y1": 800}]
        pb_bad_res = validate_plan(pb_bad, Path("."), check_files=False)
        self.assertFalse(pb_bad_res.ok)
        self.assertTrue(any("privacy_blur.regions[0]" in e for e in pb_bad_res.errors))

    def test_broll_blur_regions_ffmpeg_selective_blur(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "stripes.mp4"
            dst = td_p / "blurred.mp4"
            # Generate 240x320 vertical stripes in top and bottom halves
            w, h = 240, 320
            img = np.zeros((h, w, 3), dtype=np.uint8)
            for x in range(0, w, 8):
                if (x // 8) % 2 == 0:
                    img[:, x : x + 4, :] = 240
            raw_p = td_p / "stripes.rgb"
            raw_p.write_bytes(img.tobytes() * 6)
            subprocess.check_call([
                "ffmpeg", "-v", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30",
                "-i", str(raw_p),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12", str(src),
            ])

            _prepare_broll_clip(
                src=src,
                dst=dst,
                speed=1.0,
                width=w,
                height=h,
                fps=30,
                blur_regions=[{"x": 0, "y": 0, "w": w, "h": h // 2, "sigma": 18.0}],
            )
            out_rgb = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(dst),
                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ])
            frame = np.frombuffer(out_rgb, dtype=np.uint8).reshape(h, w, 3)
            top_std = float(frame[20:140, 20:220, 0].std())
            bot_std = float(frame[180:300, 20:220, 0].std())
            self.assertLess(top_std, 15.0, f"Blurred top region still sharp: std={top_std}")
            self.assertGreater(bot_std, 80.0, f"Unblurred bottom region lost sharpness: std={bot_std}")


class TestPublicRepoSafetyAndPackaging(unittest.TestCase):
    def test_template_package_json_pins_remotion_and_react_deps(self):
        pkg = json.loads((ENGINE_DIR / "template" / "package.json").read_text(encoding="utf-8"))
        deps = pkg.get("dependencies") or {}
        dev_deps = pkg.get("devDependencies") or {}
        for dep in ("remotion", "@remotion/cli", "react", "react-dom"):
            self.assertIn(dep, deps, f"Missing pinned dependency {dep} in template/package.json")
        self.assertIn("typescript", dev_deps)

    def test_skill_md_contains_standing_rules(self):
        skill_path = ENGINE_DIR / "SKILL.md"
        if not skill_path.is_file():
            skill_path = ENGINE_DIR.parent / "SKILL.md"
        skill = skill_path.read_text(encoding="utf-8").lower()
        self.assertIn("raw_to_reel.py", skill)
        self.assertIn("every new video effect", skill)
        self.assertIn("multi-machine rule", skill)
        self.assertIn("low-ram production servers", skill)

    def test_no_personal_paths_dashes_template_transcripts_or_denylist_hits(self):
        subtitle_ext = {".srt", ".vtt", ".ass", ".ssa", ".lrc", ".sbv"}
        transcript_keys = {"startms", "endms", "transcription", "offsets", "heard"}
        personal_path_re = re.compile(r"(/Users/|/home/[a-zA-Z0-9_-]+/)")
        text_ext = {".py", ".ts", ".tsx", ".json", ".md", ".swift", ".sh", ".txt"}

        # Optional client denylist check matching remotion-ffmpeg-video-skill/scripts/client_guard.py
        deny_patterns: list[tuple[int, re.Pattern[str]]] = []
        deny_env = os.environ.get("CLIENT_DENYLIST", "").strip()
        if deny_env:
            deny_file = Path(deny_env).expanduser()
            if deny_file.is_file():
                for idx, raw in enumerate(deny_file.read_text(encoding="utf-8").splitlines(), 1):
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("re:"):
                        pat = re.compile(line[3:], re.IGNORECASE)
                    else:
                        pat = re.compile(r"\s+".join(re.escape(w) for w in line.split()), re.IGNORECASE)
                    deny_patterns.append((idx, pat))

        for p in ENGINE_DIR.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(ENGINE_DIR).as_posix()
            if any(part in {"node_modules", "__pycache__", ".cache", ".pytest_cache"} for part in p.parts):
                continue

            if rel.startswith("template/"):
                self.assertNotIn(p.suffix.lower(), subtitle_ext, f"Subtitle file forbidden in template/: {rel}")
                if p.suffix.lower() == ".json":
                    data = json.loads(p.read_text(encoding="utf-8"))

                    def _walk_keys(obj):
                        if isinstance(obj, dict):
                            for k, v in obj.items():
                                yield str(k).lower()
                                yield from _walk_keys(v)
                        elif isinstance(obj, list):
                            for v in obj:
                                yield from _walk_keys(v)

                    found = set(_walk_keys(data)) & transcript_keys
                    self.assertFalse(found, f"Transcript keys {found} forbidden in template JSON: {rel}")

            if p.suffix.lower() in text_ext:
                txt = p.read_text(encoding="utf-8")
                # Ban em-dash and en-dash across ALL text files (matches release.sh)
                self.assertNotIn("\u2014", txt, f"Em-dash found in {rel}")
                self.assertNotIn("\u2013", txt, f"En-dash found in {rel}")
                if p.resolve() != Path(__file__).resolve():
                    self.assertIsNone(personal_path_re.search(txt), f"Personal absolute path found in {rel}")
                if deny_patterns:
                    for ln, line in enumerate(txt.splitlines(), 1):
                        for entry, pat in deny_patterns:
                            self.assertIsNone(
                                pat.search(line),
                                f"{rel}:{ln}: matches private denylist entry {entry} (text not shown)",
                            )


if __name__ == "__main__":
    unittest.main()
