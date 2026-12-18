"""Tests for the Raw to Reel tools:  python3 tools/test_tools.py
The end-to-end tests make their own synthetic media with ffmpeg (tones for words, silence between)
in a temp folder; they are skipped when ffmpeg is not installed. No real footage is used."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audio  # noqa: E402
import cutcheck  # noqa: E402
import freeze  # noqa: E402
import sheets  # noqa: E402

HAVE_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
# A synthetic "take": a tone as a spoken word from 0.5 to 1.5 s and from 2.5 to 3.5 s, silence else.
WORDS = [{"text": "one", "start": 0.5, "end": 1.5}, {"text": "two", "start": 2.5, "end": 3.5}]
VOLUME = "volume='if(between(t,0.5,1.5)+between(t,2.5,3.5),1,0)':eval=frame"


def py(*args):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)


def make_take(path, seconds=4.0):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=f=440:d={seconds}:sample_rate=48000", "-af", VOLUME,
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
                   check=True)


class Pure(unittest.TestCase):
    def test_check_cut_passes_in_silence_and_fails_inside_a_word(self):
        db = [-90.0] * 400
        ok = cutcheck.check_cut(2.0, WORDS, db, -90.0)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["last_word"], "one")
        self.assertEqual(ok["gap_ms"], 500)
        inside = cutcheck.check_cut(3.0, WORDS, db, -90.0)
        self.assertFalse(inside["ok"])
        self.assertIn("cuts the word", inside["problems"][0])
        close = cutcheck.check_cut(1.6, WORDS, db, -90.0)
        self.assertIn("only 100 ms", close["problems"][0])

    def test_check_cut_hears_a_voice_still_sounding(self):
        db = [-90.0] * 400
        db[195:200] = [-20.0] * 5
        self.assertFalse(cutcheck.check_cut(2.0, WORDS, db, -90.0)["ok"])

    def test_words_in_every_accepted_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            for data in ([{"text": "a", "start": 1, "end": 2}], [{"w": "a", "s": 1, "e": 2}],
                         {"words": [{"text": "a", "startMs": 1000, "endMs": 2000}]}):
                p = Path(tmp) / "w.json"
                p.write_text(json.dumps(data))
                self.assertEqual(audio.load_words(p), [{"text": "a", "start": 1.0, "end": 2.0}])

    def test_sheet_spans(self):
        spans = sheets.sheet_spans(0, 9.5, 0.5)
        self.assertEqual([len(s) for s in spans], [16, 4])
        self.assertEqual(spans[1][0], 8.0)

    def test_freeze_names_by_hash_and_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "reel.mp4"
            src.write_bytes(b"not really a video")
            dest, digest, new = freeze.freeze(src, Path(tmp) / "frozen")
            self.assertTrue(new)
            self.assertEqual(dest.name, f"reel-{digest[:8]}.mp4")
            self.assertFalse(dest.stat().st_mode & 0o222)
            self.assertFalse(freeze.freeze(src, Path(tmp) / "frozen")[2])


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg not installed")
class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        make_take(self.tmp / "take.mp4")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def plan(self, pieces):
        p = self.tmp / "plan.json"
        p.write_text(json.dumps({"fps": 30, "size": "360x640", "pieces": pieces}))
        return p

    def test_clean_plan_builds_a_spine_that_passes_the_cut_check(self):
        plan = self.plan([{"source": "take.mp4", "in": 0.3, "out": 1.8}, {"source": "take.mp4", "in": 2.3, "out": 4.0}])
        self.assertEqual(py(HERE / "outpoints.py", plan).returncode, 0)
        r = py(HERE / "build_spine.py", plan, self.tmp / "spine.mp4")
        self.assertEqual(r.returncode, 0, r.stderr)
        cuts = json.loads((self.tmp / "spine.mp4.cuts.json").read_text())
        self.assertEqual(cuts["cuts"], [1.5])
        self.assertAlmostEqual(audio.duration_of(self.tmp / "spine.mp4"), 3.2, delta=0.05)
        # In the spine, word one is at 0.2 to 1.2 s and word two at 1.7 to 2.7 s.
        heard = self.tmp / "heard.json"
        heard.write_text(json.dumps([{"text": "one", "start": 0.2, "end": 1.2}, {"text": "two", "start": 1.7, "end": 2.7}]))
        r = py(HERE / "cutcheck.py", self.tmp / "spine.mp4", "--cuts", self.tmp / "spine.mp4.cuts.json", "--words", heard)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(py(HERE / "build_spine.py", plan, self.tmp / "spine.mp4").returncode, 1, "must refuse to overwrite")

    def test_a_piece_cut_inside_a_word_is_caught_before_and_after(self):
        plan = self.plan([{"source": "take.mp4", "in": 0.3, "out": 1.2}, {"source": "take.mp4", "in": 2.3, "out": 4.0}])
        self.assertEqual(py(HERE / "outpoints.py", plan).returncode, 1)
        self.assertEqual(py(HERE / "build_spine.py", plan, self.tmp / "spine.mp4").returncode, 0)
        heard = self.tmp / "heard.json"
        heard.write_text(json.dumps([{"text": "one", "start": 0.2, "end": 0.9}, {"text": "two", "start": 1.1, "end": 2.1}]))
        r = py(HERE / "cutcheck.py", self.tmp / "spine.mp4", "--cuts", self.tmp / "spine.mp4.cuts.json", "--words", heard)
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_contact_sheets(self):
        out = self.tmp / "sheets"
        r = py(HERE / "sheets.py", self.tmp / "take.mp4", out, "--step", "0.5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(list(out.glob("sheet-*.jpg"))), 1)
        self.assertEqual(py(HERE / "sheets.py", self.tmp / "take.mp4", out).returncode, 1, "must refuse a used folder")


if __name__ == "__main__":
    unittest.main(verbosity=2)
