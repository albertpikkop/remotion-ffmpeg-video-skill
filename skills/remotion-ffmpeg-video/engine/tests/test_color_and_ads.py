"""Tests for colours that stay as filmed (Apple's HDR conversion and nothing else) and the ad placement rules."""
from __future__ import annotations

import contextlib
import copy
import json
import re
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

import color_convert
import spine
import colour_rule
from color_convert import apple_converter_available, convert_to_sdr, sdr_stills
from qa import evaluate_safe_area
from raw_to_reel import _build_intake_grid
from schema import caption_top, validate_plan
import end_card
from spine import (
    FINAL_COLOR_FILTER,
    _already_made,
    _build_aroll_vf,
    _mark_made,
    _prepare_broll_clip,
    _recipe,
    probe_video,
)
from test_engine import _base_plan

W, H = 270, 480


def _make_sdr_clip(path: Path) -> None:
    colours = ["0xC08468", "0xA5E0BE", "0xB4B9BA", "0x7A2436"]  # skin, mint wall, white shirt, red stripe
    inputs: list[str] = []
    for c in colours:
        inputs += ["-f", "lavfi", "-i", f"color=c={c}:s={W}x{H // 4}:r=30:d=0.5"]
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
         "[0][1][2][3]vstack=4,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-c:v", "libx264", "-crf", "4", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-colorspace", "bt709", str(path)],
        check=True,
    )


def _band_colours(path: Path) -> np.ndarray:
    """Decode the first frame as bt709 and return the colour of each of the four bands."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
         "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    ).stdout
    frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
    return np.array([np.median(frame[int(H * (i + 0.3) / 4):int(H * (i + 0.7) / 4)].reshape(-1, 3), 0) for i in range(4)])


def _through_engine(path: Path, vf: str, cwd: Path) -> np.ndarray:
    """Encode through the engine filter chain and read the band colours back."""
    out = cwd / "out.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", vf, "-frames:v", "3", "-c:v", "libx264",
         "-crf", "4", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", str(out)],
        check=True, cwd=cwd,
    )
    return _band_colours(out)


COLOUR_FILTERS = re.compile(r"\b(eq|lut|lut1d|lut3d|haldclut|curves|unsharp|hue|huesaturation|vibrance|colorbalance|colorlevels|"
                            r"colorchannelmixer|colortemperature|exposure|normalize|tonemap|zscale)=")
CSS_COLOUR = re.compile(r"\b(brightness|contrast|saturate|sepia|grayscale|hue-rotate|invert)\(|mixBlendMode")
LAID_OVER = re.compile(r"(?:background(?:Color|Image)?|backdropFilter|mask(?:Image)?)\s*:\s*(?P<what>[^\n]+)")
SEE_THROUGH = re.compile(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(0?\.\d+)\s*\)")


def dark_layers(source: str) -> list[str]:
    """Every see-through fill darker than the middle: laid over his picture it is a dark box, whatever it is called."""
    fills = [m.group("what") for m in LAID_OVER.finditer(source)]
    return [fill for fill in fills if "blur(" in fill or any(max(map(int, m.groups()[:3])) < 128 for m in SEE_THROUGH.finditer(fill))]


class TestColoursStayAsFilmed(unittest.TestCase):
    """The colours of a video are never changed, on the speaker or on a scene."""

    def test_the_speaker_keeps_his_colours(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            _make_sdr_clip(work / "in.mp4")
            for crop in (None, {"x": 0, "y": 0, "w": W, "h": H}):
                shift = _through_engine(work / "in.mp4", _build_aroll_vf(W, H, 30, crop), work) - _band_colours(work / "in.mp4")
                self.assertLessEqual(np.abs(shift).max(), 1.0, shift)

    def test_a_scene_keeps_its_colours(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            _make_sdr_clip(work / "in.mp4")
            _prepare_broll_clip(work / "in.mp4", work / "scene.mp4", speed=1.0, width=W, height=H, fps=30)
            shift = _band_colours(work / "scene.mp4") - _band_colours(work / "in.mp4")
            self.assertLessEqual(np.abs(shift).max(), 1.0, shift)

    def test_no_step_of_the_engine_can_change_a_colour(self):
        for path in sorted([*ENGINE_DIR.glob("*.py"), *(ENGINE_DIR / "template" / "src").glob("*.ts*")]):
            found = (CSS_COLOUR if path.suffix.startswith(".ts") else COLOUR_FILTERS).search(path.read_text(encoding="utf-8"))
            self.assertIsNone(found, f"{path.name}: {found and found.group(0)}")

    def test_no_dark_layer_lies_over_the_picture(self):
        self.assertTrue(dark_layers("background: isPill ? 'rgba(10,10,12,0.8)' : undefined,"), "the old box behind the captions")
        self.assertFalse(dark_layers("background: isNewest ? 'rgba(231, 139, 47, 0.16)' : 'transparent',"))
        for path in sorted((ENGINE_DIR / "template" / "src").glob("*.tsx")):
            self.assertEqual(dark_layers(path.read_text(encoding="utf-8")), [], path.name)

    def test_only_the_button_of_the_last_card_has_a_shadow(self):
        """Under that button there is the card. Every other one would darken the footage beside a window or a card."""
        shadows = [s for path in sorted((ENGINE_DIR / "template" / "src").glob("*.tsx")) for s in re.findall(r"boxShadow: '([^']*)'", path.read_text(encoding="utf-8"))]
        self.assertEqual([s for s in shadows if s != "none"], ["0 14px 36px rgba(14,16,20,0.16)"])

    def _refusals(self, change) -> list[str]:
        plan = copy.deepcopy(_base_plan())
        change(plan)
        return [e for e in validate_plan(plan, Path("."), check_files=False).errors if colour_rule.RULE in e]

    def test_a_plan_that_asks_for_another_colour_is_refused_with_the_reason(self):
        def panel(**asked):
            return lambda p: p.update(headline_panel={"enabled": True, "pages": [], **asked})

        for name, change in {
            "color_grade (contrast)": lambda p: p["source"].update(color_grade={"contrast": 1.06}),
            "color_grade (saturation, gamma)": lambda p: p["source"].update(color_grade={"contrast": 1, "saturation": 1.08, "gamma": 0.95}),
            "color_grade (warmth)": lambda p: p["source"].update(color_grade={"warmth": 0.2}),
            "color_grade: take it out": lambda p: p["source"].update(color_grade="warm"),
            "color_grade.lut": lambda p: p["source"].update(color_grade={"lut": "grade.cube"}),
            "pieces[0].unsharp": lambda p: p["pieces"][0].update(unsharp=True),
            "shots[0].topScrim": lambda p: p["shots"][0].update(topScrim=0.5),
            "shots[1].lowerFade": lambda p: p["shots"][1].update(lowerFade=0.3),
            "look 'panel'": panel(look="panel"),
            "look 'room'": panel(look="room"),
            "dim_opacity": panel(dim_opacity=0.4),
            "room, solid_until": panel(room={}, solid_until=600),
        }.items():
            found = self._refusals(change)
            self.assertTrue(any(name in e for e in found), (name, found))

    def test_a_colour_setting_is_refused_wherever_it_stands(self):
        for name, change in {
            "broll[0].color_grade": lambda p: p["broll"][0].update(color_grade={"contrast": 1.1}),
            "broll[0].lut": lambda p: p["broll"][0].update(lut="warm.cube"),
            "shots[0].filter": lambda p: p["shots"][0].update(filter="brightness(0.8)"),
            "shots[1].top_scrim": lambda p: p["shots"][1].update(top_scrim=0.4),
            "pieces[0].saturation": lambda p: p["pieces"][0].update(saturation=1.2),
            "source.vignette": lambda p: p["source"].update(vignette=True),
            "color_grade": lambda p: p.update(color_grade={"lut": "warm.cube"}),
            "lut": lambda p: p.update(lut="warm.cube"),
        }.items():
            found = self._refusals(change)
            self.assertEqual(len([e for e in found if e.startswith(f"{name}: ")]), 1, (name, found))

    def test_words_on_the_screen_are_no_colour_settings(self):
        self.assertEqual(self._refusals(lambda p: p["captions"][0].update(text="Filter coffee")), [])

    def test_a_plan_that_asks_for_no_change_is_fine(self):
        def neutral(plan):
            plan["source"].update(color_grade={"contrast": 1.0, "saturation": 1, "gamma": 1.0})
            plan["shots"][0].update(topScrim=0, lowerFade=0.0, filter=None)
            plan["broll"][0].update(color_grade={"contrast": 1.0, "saturation": 1.0}, lut="", vignette=False)

        self.assertEqual(self._refusals(neutral), [])
        self.assertEqual(self._refusals(lambda plan: None), [])


def _exact_bands(path: Path, kr: float, kb: float, full: bool) -> np.ndarray:
    """Band colours worked out from the stored Y, U and V, so no converter rounding gets into the measurement."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    data = np.frombuffer(raw, np.uint8)[: W * H * 3 // 2].astype(float)
    planes = (data[: W * H].reshape(H, W), data[W * H: W * H * 5 // 4].reshape(H // 2, W // 2),
              data[W * H * 5 // 4:].reshape(H // 2, W // 2))
    bands = []
    for i in range(4):
        lo, hi = int(H * (i + 0.3) / 8), int(H * (i + 0.7) / 8)
        y, u, v = planes[0][2 * lo:2 * hi].mean(), planes[1][lo:hi].mean() - 128, planes[2][lo:hi].mean() - 128
        y, u, v = (y / 255, u / 255, v / 255) if full else ((y - 16) / 219, u / 224, v / 224)
        r, b = y + 2 * (1 - kr) * v, y + 2 * (1 - kb) * u
        bands.append([255 * r, 255 * (y - kr * r - kb * b) / (1 - kr - kb), 255 * b])
    return np.array(bands)


class TestFinalStep(unittest.TestCase):
    def test_last_encode_keeps_colours_of_the_rendered_frames(self):
        """Remotion writes full-range BT.601 frames; orange, cream, mint wall and skin must survive the last encode."""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            inputs: list[str] = []
            for c in ("0xE78B2F", "0xFAF1E4", "0xA5E0BE", "0xC08468"):
                inputs += ["-f", "lavfi", "-i", f"color=c={c}:s={W}x{H // 4}:r=30:d=0.5"]
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
                 "[0][1][2][3]vstack=4,scale=out_color_matrix=bt601:out_range=full,format=yuvj420p",
                 "-c:v", "libx264", "-crf", "4", "-color_range", "pc", "-colorspace", "bt470bg", str(work / "in.mp4")],
                check=True,
            )
            _through_engine(work / "in.mp4", FINAL_COLOR_FILTER, work)
            before = _exact_bands(work / "in.mp4", 0.299, 0.114, True)
            shift = _exact_bands(work / "out.mp4", 0.2126, 0.0722, False) - before
            self.assertLessEqual(np.abs(shift).max(), 1.5, shift)


def _make_hlg_clip(path: Path, seconds: float, fps: int = 30) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={fps}:d={seconds}",
         "-vf", "format=p010le", "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", "6M",
         "-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", str(path)],
        check=True,
    )


class TestHdrConversion(unittest.TestCase):
    def test_other_machines_stop_on_hdr_instead_of_guessing_its_colours(self):
        phone = {"is_hdr": True, "duration_s": 3.0, "fps": 30.0}
        with tempfile.TemporaryDirectory() as td, mock.patch.object(color_convert.platform, "system", return_value="Linux"):
            root = Path(td)
            self.assertFalse(apple_converter_available())
            self.assertIsNone(convert_to_sdr(Path("x.mov"), Path("nowhere"), 30))
            self.assertIsNone(sdr_stills(Path("x.mov"), Path("nowhere/s"), [1.0]))
            with mock.patch("spine.probe_video", return_value=phone), self.assertRaisesRegex(RuntimeError, "x.mov is iPhone HDR.*on a Mac"):
                _prepare_broll_clip(Path("x.mov"), root / "scene.mp4", speed=1.0, width=W, height=H, fps=30)
            with self.assertRaisesRegex(RuntimeError, "x.mov is iPhone HDR.*on a Mac"):
                _build_intake_grid(Path("x.mov"), 3.0, root / "grid.png", root / "stills", is_hdr=True)

    @unittest.skipUnless(apple_converter_available(), "needs a Mac with swiftc")
    def test_hlg_clip_becomes_tagged_sdr_with_no_location(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "hlg.mov"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=30:d=2",
                 "-vf", "format=p010le", "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", "4M",
                 "-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
                 "-colorspace", "bt2020nc", "-metadata", "location=+12.3456-045.6789/",
                 "-metadata", "com.apple.quicktime.location.ISO6709=+12.3456-045.6789/",
                 "-movflags", "use_metadata_tags", str(src)],
                check=True,
            )
            self.assertTrue(probe_video(src)["is_hdr"])
            full = convert_to_sdr(src, root / "hdr", 30)
            part = convert_to_sdr(src, root / "hdr", 30, start_s=0.5, dur_s=1.0)
            self.assertEqual(full, convert_to_sdr(src, root / "hdr", 30), "second call must use the saved copy")
            self.assertNotEqual(full, part)
            for path, seconds in ((full, 2.0), (part, 1.0)):
                info = probe_video(path)
                self.assertFalse(info["is_hdr"])
                self.assertAlmostEqual(info["duration_s"], seconds, delta=0.07)
                meta = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                    check=True, capture_output=True, text=True,
                ).stdout
                self.assertNotIn("45.6789", meta)  # a point in the open ocean, no place of anybody
                video = next(s for s in json.loads(meta)["streams"] if s["codec_type"] == "video")
                self.assertEqual(video["color_transfer"], "bt709")
            stills = sdr_stills(src, root / "st" / "f", [0.2, 1.2])
            self.assertEqual([p.is_file() for p in stills], [True, True])

    def test_a_stuck_converter_gets_a_clean_copy_and_then_a_clear_stop(self):
        with tempfile.TemporaryDirectory() as td:
            root, calls = Path(td), []
            src = root / "cut.mov"
            src.write_bytes(b"clip")

            def converter(cmd, limit_s=0.0, hangs=(str(src),)):
                calls.append(cmd[2])
                if cmd[2] in hangs or "*" in hangs:
                    raise color_convert.ConverterStuck("no result")
                Path(cmd[3]).write_bytes(b"sdr")

            with mock.patch.object(color_convert, "apple_converter_available", return_value=True), \
                    mock.patch.object(color_convert, "_converter_tool", return_value=Path("tool")), \
                    mock.patch.object(color_convert, "_clean_copy", side_effect=lambda s, d, *_: d.write_bytes(b"clean")):
                with mock.patch.object(color_convert, "_run", side_effect=converter):
                    out = convert_to_sdr(src, root / "sdr", 30, start_s=1.0, dur_s=2.0)
                self.assertEqual(out.read_bytes(), b"sdr")
                self.assertTrue(Path(calls[1]).name.startswith("clean-"))
                with mock.patch.object(color_convert, "_run", side_effect=lambda c, limit_s=0.0: converter(c, limit_s, ("*",))):
                    with self.assertRaises(color_convert.ConverterStuck):
                        convert_to_sdr(src, root / "sdr", 30, start_s=3.0, dur_s=2.0)

    def stuck_tool(self, folder: Path, real: Path | None = None) -> Path:
        """A converter that hangs on every file but a clean copy, as Apple's does with some cut-down phone clips."""
        tool = folder / "stuck-converter"
        good = f'exec "{real}" "$@"' if real else 'if [ "$1" = clip ]; then echo sdr > "$3"; else n=0; p="$3"; shift 3; for t in "$@"; do n=$((n+1)); echo png > "${p}_$n.png"; done; fi'
        tool.write_text(f'#!/bin/sh\ncase "$(basename "$2")" in clean-*) {good} ;; *) sleep 4; exit 1 ;; esac\n', encoding="utf-8")
        tool.chmod(0o755)
        return tool

    @contextlib.contextmanager
    def with_tool(self, tool: Path):
        """This converter in place of Apple's. The hanging one is stopped after a moment here, whatever limit the engine
        asks for; the limits it asked for are handed back. A good conversion keeps its own limit, also on a busy Mac."""
        asked, really_run = [], color_convert._run

        def run(cmd, limit_s=color_convert.WHOLE_CLIP_LIMIT_S):
            hangs = cmd[0] == str(tool) and not Path(cmd[2]).name.startswith("clean-")
            asked.extend([limit_s] if hangs else [])
            really_run(cmd, 0.4 if hangs else limit_s)

        with mock.patch.multiple(color_convert, _run=run, _converter_tool=lambda: tool, apple_converter_available=lambda: True):
            yield asked

    def test_a_whole_recording_that_makes_it_hang_gets_a_clean_copy_soon(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "cut-down.mov"
            src.write_bytes(b"clip")
            with self.with_tool(self.stuck_tool(root)) as asked, mock.patch.object(color_convert, "_clean_copy", side_effect=lambda s, d, *_: d.write_bytes(b"clean")):
                self.assertEqual(convert_to_sdr(src, root / "sdr", 30).read_text(encoding="utf-8").strip(), "sdr")
                self.assertEqual([p.is_file() for p in sdr_stills(src, root / "stills" / "f", [0.2, 0.9])], [True, True])
            self.assertEqual(len(asked), 2, "one try each, then the clean copy")
            self.assertLessEqual(max(asked), 60, "nobody waits twenty minutes")
            self.assertEqual(sorted(p.name[:4] for p in (root / "sdr").iterdir()), ["sdr-"], "no half made copies are left")

    @unittest.skipUnless(apple_converter_available(), "needs a Mac with swiftc")
    def test_the_clean_copy_of_a_whole_recording_has_all_of_it(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "phone.mov"
            _make_hlg_clip(src, 2.0)
            with self.with_tool(self.stuck_tool(root, color_convert._converter_tool())):
                made = probe_video(convert_to_sdr(src, root / "sdr", 30))
            self.assertFalse(made["is_hdr"])
            self.assertAlmostEqual(made["duration_s"], 2.0, delta=0.05)

    def test_a_stretch_is_converted_with_a_run_up_that_is_dropped(self):
        """Apple's converter makes the first frame far too light where it starts inside a recording."""
        phone = {"is_hdr": True, "duration_s": 20.0, "fps": 30.0}
        for wanted, starts, drops in ((5.0, 4.5, 0.5), (0.2, 0.0, 0.2), (0.0, 0.0, 1 / 30)):
            with self.subTest(wanted), mock.patch("spine.probe_video", return_value=phone), mock.patch("spine.colour_note", return_value=""), \
                    mock.patch("spine.convert_to_sdr", return_value=Path("sdr.mov")) as convert, mock.patch("spine.run_cmd", return_value=("", "")) as run:
                spine._prepare_broll_clip(Path("x.mov"), Path("out.mp4"), 1.0, 1080, 1920, 30, wanted, 2.0)
                self.assertAlmostEqual(convert.call_args.args[3], starts, places=3)
                self.assertGreater(convert.call_args.args[4], 2.0 + drops)
                command = run.call_args_list[0].args[0]
                self.assertAlmostEqual(float(command[command.index("-ss") + 1]), drops, delta=0.01)
                self.assertEqual("tpad=start=1" in " ".join(command), wanted == 0.0)

    def test_the_time_limit_is_real(self):
        with self.assertRaises(color_convert.ConverterStuck):
            color_convert._run(["sleep", "5"], limit_s=0.2)

    @unittest.skipUnless(apple_converter_available(), "needs a Mac with swiftc")
    def test_slowed_60fps_hdr_clip_keeps_every_frame(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src, out = root / "hlg60.mov", root / "slow.mp4"
            _make_hlg_clip(src, 1.0, fps=60)
            _prepare_broll_clip(src, out, speed=0.5, width=W, height=H, fps=30, sdr_dir=root / "sdr")
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(out), "-vf", "format=gray", "-f", "rawvideo", "-"],
                check=True, capture_output=True,
            ).stdout
            frames = np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(int)
            still = sum(np.abs(a - b).mean() < 0.05 for a, b in zip(frames[2:-3], frames[3:-2]))
            self.assertGreater(len(frames), 50)
            self.assertLessEqual(still, 1, f"{still} repeated frames of {len(frames)}: the clip judders")


class TestReuse(unittest.TestCase):
    def test_a_clip_is_reused_only_for_the_same_recipe(self):
        with tempfile.TemporaryDirectory() as td:
            src, clip = Path(td) / "src.mov", Path(td) / "clip.mp4"
            src.write_bytes(b"one")
            recipe = _recipe([{"speed": 1.0}], [src])
            self.assertFalse(_already_made(clip, recipe), "nothing was made yet")
            clip.write_bytes(b"video")
            self.assertFalse(_already_made(clip, recipe), "a clip without a note may be half written")
            _mark_made(clip, recipe)
            self.assertTrue(_already_made(clip, recipe))
            self.assertNotEqual(recipe, _recipe([{"speed": 0.5}], [src]))
            src.write_bytes(b"another")
            self.assertNotEqual(recipe, _recipe([{"speed": 1.0}], [src]))
            self.assertFalse(_already_made(clip, "something else"))
            self.assertFalse(_already_made(clip, recipe), "a refused clip must be made again")

    def test_recipe_changes_when_the_converter_appears(self):
        with mock.patch("spine.apple_converter_available", return_value=False):
            without = _recipe(["x"], [])
        with mock.patch("spine.apple_converter_available", return_value=True):
            self.assertNotEqual(without, _recipe(["x"], []))


class TestAdPlacement(unittest.TestCase):
    def setUp(self):
        whole = mock.patch.object(end_card, "LEAST_S", 0.0)  # these small plans have a card of a second; its length has a test of its own
        whole.start()
        self.addCleanup(whole.stop)

    def _ad_plan(self) -> dict:
        plan = _base_plan()
        plan.pop("fact_cards", None)
        plan.update({
            "placement": "ad", "overlay_mode": "clean_talking_head", "caption_y": 1120, "caption_style": "clean_text",
            "memory_points": {
                "enabled": True, "layout": "overlay_plain", "top": 312, "margin_x": 65, "font_size": 38,
                "line_height": 44, "items": [{"t0": 0.5, "text": "One short point"}],
            },
            "end_cta": {"enabled": True, "mode": "end_card", "start_s": 18.2, "title": "Free tasting"},
            "qa": {"safe_area": {"enabled": True, "top_px": 300, "bottom_px": 672, "left_px": 65, "right_px": 65}},
        })
        return plan

    def _errors(self, change=None) -> list[str]:
        plan = copy.deepcopy(self._ad_plan())
        if change:
            change(plan)
        return validate_plan(plan, Path("."), check_files=False).errors

    def test_ad_layout_passes_and_measures_inside_the_box(self):
        self.assertEqual(self._errors(), [])
        report = evaluate_safe_area(self._ad_plan())
        self.assertLessEqual(report["caption_bounds"]["max_y1"], 1248)

    def test_reel_positions_are_refused_for_an_ad_and_the_other_way_round(self):
        self.assertTrue(any("caption_y" in e for e in self._errors(lambda p: p.update(caption_y=1365))))
        self.assertTrue(any("caption_y" in e for e in self._errors(lambda p: p.update(placement="reel"))))
        self.assertTrue(any("placement" in e for e in self._errors(lambda p: p.update(placement="poster"))))

    def test_one_caption_default_for_check_render_and_qa(self):
        plan = self._ad_plan()
        plan.pop("caption_y")
        self.assertEqual((caption_top(plan), caption_top({})), (1120, 1255))
        self.assertEqual(self._errors(lambda p: p.pop("caption_y")), [])
        self.assertEqual(evaluate_safe_area(plan)["caption_bounds"]["min_y0"], 1120)

    def test_text_that_meta_would_cut_or_cover_is_refused(self):
        self.assertTrue(any("memory_points.top" in e for e in self._errors(lambda p: p["memory_points"].update(top=118))))
        self.assertTrue(any("margin_x" in e for e in self._errors(lambda p: p["memory_points"].update(margin_x=44))))
        self.assertTrue(any("safe_area" in e for e in self._errors(lambda p: p["qa"].pop("safe_area"))))
        self.assertTrue(any("bottom_px" in e for e in self._errors(lambda p: p["qa"]["safe_area"].update(bottom_px=380))))
        self.assertTrue(any("end_cta.mode" in e for e in self._errors(lambda p: p["end_cta"].update(mode="lower_pill"))))
        self.assertTrue(any("end_cta.mode" in e for e in self._errors(lambda p: p["end_cta"].update(mode="top_card"))))
        card = {"t0": 1.0, "t1": 2.0, "headline": "Hi", "top": 290}
        self.assertTrue(any("fact_cards[0].top" in e for e in self._errors(lambda p: p.update(fact_cards=[card]))))
        self.assertTrue(any("wipe" in e for e in self._errors(lambda p: p["shots"][0].update(kind="raw_vs_edited_wipe"))))


if __name__ == "__main__":
    unittest.main()
