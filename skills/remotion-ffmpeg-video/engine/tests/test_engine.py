"""Unit tests for Raw-to-Reel Engine: schema, security allowlists, QA, atomic freeze, env compat, and public-safety guard."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))

from privacy_blur import blur_band_normconv, make_zone_mask
from qa import (
    check_banned_terms_text,
    check_faststart_moov_first,
    evaluate_cut_gaps,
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
    map_timeline_to_source,
    validate_plan,
)
from spine import _build_aroll_vf


def _base_plan() -> dict:
    return {
        "name": "unit-test-reel",
        "title": "Unit Test Sample Reel",
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "caption_y": 1255,
        "source": {"path": "raw-speaker.mov", "hdr": "auto"},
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
            _build_aroll_vf(1080, 1920, 30, False, {"x": "100'evil", "y": 0, "w": 500, "h": 500}, False, {})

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


class TestCutGapFreezeAndEnvCompat(unittest.TestCase):
    def test_cut_gap_pass_and_fail_thresholds(self):
        rms = np.full(2000, -48.0, dtype=np.float32)
        rms[950:980] = -20.0
        rms[1020:1840] = -20.0
        words = [
            {"s": 9.40, "e": 9.80, "w": "filter"},
            {"s": 10.22, "e": 10.50, "w": "next"},
            {"s": 18.10, "e": 18.40, "w": "morning"},
        ]
        res_pass = evaluate_cut_gaps([10.0], words, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertTrue(res_pass["all_cuts_pass"])
        self.assertEqual(res_pass["cuts"][0]["whisper_gap_ms"], 200)
        self.assertTrue(res_pass["end_hold_pass"])
        self.assertAlmostEqual(res_pass["end_tail_whisper_s"], 1.6, places=2)

        words_clipped = copy.deepcopy(words)
        words_clipped[0]["e"] = 9.94
        res_fail = evaluate_cut_gaps([10.0], words_clipped, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertFalse(res_fail["all_cuts_pass"])
        self.assertEqual(res_fail["cuts"][0]["whisper_gap_ms"], 60)

        words_short_end = copy.deepcopy(words)
        words_short_end[-1]["e"] = 19.80
        res_end_fail = evaluate_cut_gaps([10.0], words_short_end, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertFalse(res_end_fail["end_hold_pass"])

    def test_whisper_post_cut_word_never_counted_as_pre_cut(self):
        rms = np.full(2000, -48.0, dtype=np.float32)
        rms[920:950] = -20.0
        rms[1002:1020] = -20.0
        words_smear = [
            {"s": 9.20, "e": 9.50, "w": "done"},
            {"s": 9.50, "e": 10.12, "w": "next"},
            {"s": 18.00, "e": 18.40, "w": "end"},
        ]
        res = evaluate_cut_gaps([10.0], words_smear, rms, floor_db=-48.0, dur_s=20.0, min_cut_gap_ms=150, min_end_hold_s=0.5)
        self.assertTrue(res["all_cuts_pass"])
        self.assertEqual(res["cuts"][0]["last_word"], "done")
        self.assertEqual(res["cuts"][0]["next_word"], "next")
        self.assertEqual(res["cuts"][0]["whisper_gap_ms"], 500)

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
