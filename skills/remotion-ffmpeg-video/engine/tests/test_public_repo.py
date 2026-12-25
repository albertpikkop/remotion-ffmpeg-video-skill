"""This engine is also a public repo: nothing private in it, only fonts it uses, documents that say what the code does,
and tests that also run on a machine with nothing but numpy, Pillow and ffmpeg."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))

import schema

FONT_DIR = ENGINE_DIR / "template" / "public" / "fonts"
TEXT_FILES = {".py", ".md", ".ts", ".tsx", ".json", ".swift", ".txt"}
NOT_OURS = {".cache", "node_modules", "__pycache__"}

MADE_UP_PLACE = "+12.3456-045.6789/"  # a point in the open ocean
PLACE = re.compile(r"[+-]\d{2}(?:\.\d+)?[+-]\d{3}(?:\.\d+)?/")
PHONE = re.compile(r"\+\d[\d ()-]{8,}\d")
WEB = re.compile(r"\b[a-z0-9-]+\.(?:com|in|io|ai|co|org|net|shop|store)\b|(?<=[\"'])@[a-z0-9_.]+(?![a-z0-9_./])", re.I)
MADE_UP_WEB = re.compile(r"example\.com|@[a-z0-9_]+\.example|(?:github|sil)\.(?:com|org)", re.I)
REAL = {
    "an address": re.compile(r"\bsector[ -]?\d|\bS\.?C\.?O\.? ?\d|\b(?:shop|flat|house|plot) no\b", re.I),
    "a price": re.compile("\u20b9|\\b(?:rs|inr)\\.? ?\\d", re.I),
    # The words in tests and examples are invented and English. A Hindi sentence came from somebody's recording
    "a sentence from a recording": re.compile(r"\b(?:hai|hain|nahi|nahin|kya|kyun|aap|aapka|aapki|aapke|hum|mera|meri|mere|apna|apni|apne|karo|karna|karke|raha|rahi|rahe|mein|yeh|woh|aur|bahut|lekin|wala|wali|wale)\b", re.I),
}


def text_files() -> dict[str, str]:
    """Every text file of the engine but this one, which names what it looks for."""
    files = [p for p in sorted(ENGINE_DIR.rglob("*")) if p.suffix in TEXT_FILES and p.is_file() and p != Path(__file__).resolve()]
    return {str(p.relative_to(ENGINE_DIR)): p.read_text(encoding="utf-8") for p in files if not NOT_OURS & set(p.relative_to(ENGINE_DIR).parts)}


class TestNothingPrivate(unittest.TestCase):
    def found(self, what: re.Pattern, fine=lambda text: False) -> list[str]:
        return [f"{name}:{n}" for name, text in text_files().items() for n, line in enumerate(text.splitlines(), 1)
                if any(not fine(hit.group()) for hit in what.finditer(line))]

    def test_no_real_address_price_or_sentence(self):
        for kind, what in REAL.items():
            self.assertEqual(self.found(what), [], kind)

    def test_places_phone_numbers_and_web_names_are_made_up(self):
        self.assertEqual(self.found(PLACE, lambda text: text == MADE_UP_PLACE), [])
        self.assertEqual(self.found(PHONE, lambda text: " 555 " in text), [])
        self.assertEqual(self.found(WEB, lambda text: MADE_UP_WEB.fullmatch(text) is not None), [])


class TestWhatGoesWithIt(unittest.TestCase):
    def test_every_font_is_used_and_has_its_licence(self):
        fonts = sorted(p.name for p in FONT_DIR.glob("*.ttf"))
        code = "\n".join(text for name, text in text_files().items() if name.endswith((".py", ".tsx")))
        self.assertEqual([name for name in fonts if name not in code], [], "a font nobody uses")
        families = {name.split("-")[0] for name in fonts}
        self.assertEqual(sorted(p.name for p in FONT_DIR.glob("*.txt")), sorted(f"{family}-OFL.txt" for family in families))
        for family in families:
            self.assertIn("SIL Open Font License, Version 1.1", (FONT_DIR / f"{family}-OFL.txt").read_text(encoding="utf-8"))

    def run_without(self, code: str) -> subprocess.CompletedProcess:
        blocked = "import sys; sys.modules.update(cv2=None, faster_whisper=None); sys.path[:0] = ['tests', '.']; import unittest; "
        return subprocess.run([sys.executable, "-c", blocked + code], cwd=ENGINE_DIR, capture_output=True, text=True)

    def test_the_screen_tests_are_left_out_without_opencv(self):
        done = self.run_without("unittest.main(module='test_still_screen', argv=['x'])")
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertRegex(done.stderr, r"OK \(skipped=\d+\)")

    def test_every_test_file_opens_without_opencv_and_whisper(self):
        names = [p.stem for p in sorted(Path(__file__).parent.glob("test_*.py"))]
        done = self.run_without(f"load = unittest.TestLoader(); load.loadTestsFromNames({names!r}); print(load.errors); sys.exit(bool(load.errors))")
        self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-1500:])


class TestDocuments(unittest.TestCase):
    """The words of README.md and REFERENCE.md against the code. SKILL.md is only the short way through."""

    REFUSED = ("lowerFade", "topScrim", "color_grade", ".cube", '"pill"', "source.hdr", '"hdr"', "vignette", "clean grade", "stdlib only", "Warm only")

    @classmethod
    def setUpClass(cls):
        files = [ENGINE_DIR / "README.md", *(p for p in (ENGINE_DIR / "REFERENCE.md",) if p.is_file())]
        cls.documents = {p.name: p.read_text(encoding="utf-8") for p in files}

    def test_the_samples_are_plans_that_pass(self):
        inside = re.search(r"```json\n(.*?)```", (ENGINE_DIR / "examples" / "large-words-plan.md").read_text(encoding="utf-8"), re.S)
        plans = {"large words": json.loads(inside.group(1)), "captions": schema.load_plan(ENGINE_DIR / "examples" / "sample-reel-plan.json")}
        for name, plan in plans.items():
            found = schema.validate_plan(plan, ENGINE_DIR, check_files=False)
            self.assertEqual(found.errors, [], name)
            self.assertNotIn("hdr", plan["source"], "a setting that does nothing")
        self.assertTrue(plans["large words"]["still_screen"]["enabled"] and plans["large words"]["end_cta"]["style"] == "dark")

    def test_nothing_is_recommended_that_is_refused_or_gone(self):
        for name, text in self.documents.items():
            self.assertEqual([word for word in self.REFUSED if word in text], [], name)
            self.assertEqual(text.count("never changed"), 1, f"{name}: the colour rule stands there once")
            self.assertLess(text.index("never changed"), 0.2 * len(text), f"{name}: near the top")

    def test_the_numbers_are_the_ones_of_the_plan_check(self):
        for name, text in self.documents.items():
            for least, most in ((schema.SAFE_LOGO_WIDTH_MIN, schema.SAFE_LOGO_WIDTH_MAX), (schema.SAFE_LOGO_TOP_MIN, schema.SAFE_LOGO_TOP_MAX),
                                (schema.SAFE_CAPTION_Y_MIN, schema.SAFE_CAPTION_Y_MAX), (schema.SAFE_CARD_TOP_MIN, schema.SAFE_CARD_TOP_MAX)):
                self.assertIn(f"{least}..{most}", text, name)
            self.assertEqual({found for found in re.findall(r"`width: ([\d.]+)`", text)}, {f"{schema.SAFE_LOGO_WIDTH_MIN}..{schema.SAFE_LOGO_WIDTH_MAX}"}, name)

    def test_every_part_and_every_check_is_explained(self):
        checks = set(re.findall(r'"([a-z0-9_]+)": "PASS" if|checks\["([a-z_]+)"\]', (ENGINE_DIR / "qa.py").read_text(encoding="utf-8")))
        names = {first or second for first, second in checks}
        self.assertGreaterEqual(len(names), 15)
        self.assertEqual(sorted(name for name in names if name not in self.documents["README.md"]), [])
        for name, text in self.documents.items():
            for part in ("headline_panel", "still_screen", '"style": "dark"', "headline_words_drawn_pass", "need a Mac", "OpenCV", "large-words-plan.md"):
                self.assertIn(part, text, name)


if __name__ == "__main__":
    unittest.main()
