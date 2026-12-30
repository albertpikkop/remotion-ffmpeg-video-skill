"""Small fact cards beside the words panel: allowed only where, at every moment a card stands, it keeps off the words and the face."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_DIR))

import headline_panel as hp  # noqa: E402
from test_headline_panel import base_plan, errors_of, words  # noqa: E402

TOP_BOX = [65, 300, 1015, 600]  # words high up, where a card at the top would stand
LOW_FACE = [500, 1300, 900, 1700]  # his face well under the top strip


def card(**more) -> dict:
    return {"t0": 0.2, "t1": 2.8, "kicker": "Test town", "headline": "Rain ==+12%== in 2 years", "sub": "Source: Made-up survey", "top": 300, **more}


def plan_with(cards: list[dict], first_box: list[int] | None = None, face: list[int] | None = LOW_FACE) -> dict:
    plan = base_plan()
    if first_box:
        plan["headline_panel"]["pages"][0]["box"] = first_box
    if face:
        plan["headline_panel"]["face_box"] = face
    return {**plan, "fact_cards": cards}


def card_errors(plan: dict) -> list[str]:
    return [e for e in errors_of(plan) if "fact_cards" in e or "already shows his words" in e]


class CardsBesideWords(unittest.TestCase):
    def test_a_card_clear_of_the_words_and_the_face_passes(self):
        self.assertEqual(card_errors(plan_with([card()])), [])

    def test_a_card_on_the_words_is_refused(self):
        found = card_errors(plan_with([card()], first_box=TOP_BOX))
        self.assertTrue(any("fact_cards[0]" in e and "words" in e for e in found), found)

    def test_the_card_is_checked_against_the_page_of_its_own_time(self):
        late = card(t0=3.2, t1=5.8)  # the second page lists items from y 479: too close under a card at 300 to 470
        found = card_errors(plan_with([late], first_box=TOP_BOX))
        self.assertTrue(any("pages[1]" in e for e in found), found)
        self.assertFalse(any("pages[0]" in e for e in found), found)

    def test_a_card_on_his_face_is_refused(self):
        found = card_errors(plan_with([card()], face=[100, 0, 980, 400]))
        self.assertTrue(any("fact_cards[0]" in e and "face" in e for e in found), found)

    def test_a_line_too_wide_for_the_card_is_refused(self):
        wide = card(headline="A headline far too long to stand on one line of a card")
        found = card_errors(plan_with([wide]))
        self.assertTrue(any("fact_cards[0]" in e and "wider" in e for e in found), found)

    def test_a_card_still_standing_at_the_last_card_is_refused(self):
        plan = plan_with([card(t0=7.0, t1=9.5)])
        plan = {**plan, "end_cta": {"enabled": True, "mode": "end_card", "start_s": 9.0, "title": "Test", "sub": "x", "url": "x"}}
        found = card_errors(plan)
        self.assertTrue(any("fact_cards[0]" in e and "last card" in e for e in found), found)

    def test_a_card_too_short_to_read_is_refused(self):
        found = card_errors(plan_with([card(t0=0.2, t1=1.0)]))
        self.assertTrue(any("fact_cards[0]" in e and "too short" in e for e in found), found)

    def test_a_card_outside_the_safe_area_is_refused(self):
        plan = plan_with([card()])
        plan["qa"]["safe_area"] = {**plan["qa"]["safe_area"], "right_px": 400}
        found = card_errors(plan)
        self.assertTrue(any("fact_cards[0]" in e and "safe area" in e for e in found), found)

    def test_a_card_before_a_top_card_end_is_checked_in_every_mode(self):
        plan = {**plan_with([card(t0=7.0, t1=9.5)]), "end_cta": {"enabled": True, "mode": "top_card", "start_s": 9.0}}
        self.assertTrue(any("last card" in e for e in hp.card_errors(plan)))

    def test_a_card_on_the_logo_is_refused(self):
        plan = plan_with([card()])
        plan["headline_panel"]["logo"] = {"box": [400, 320, 200, 100]}
        self.assertTrue(any("logo" in e for e in hp.card_errors(plan)), hp.card_errors(plan))

    def test_a_card_over_broll_with_unknown_faces_is_refused(self):
        plan = plan_with([card()])
        plan["shots"] = [{"t0": 0.0, "t1": 9.0, "kind": "broll_full", "clip": "b1"}, plan["shots"][1]]
        self.assertTrue(any("nobody says where a face is" in e for e in hp.card_errors(plan)), hp.card_errors(plan))

    def test_the_template_draws_cards_beside_the_panel(self):
        tsx = (ENGINE_DIR / "template" / "src" / "Reel.tsx").read_text()
        branch = tsx[tsx.index("if (headlinePanel?.enabled) {"):]
        branch = branch[:branch.index("const isPipOverBroll")]
        self.assertIn("factCards.map((c, idx) => renderFactCard(c, idx))", branch)

    def test_captions_beside_the_panel_are_still_refused(self):
        plan = {**plan_with([]), "captions": [{"t0": 0.2, "t1": 2.0, "text": "Hello there"}]}
        self.assertTrue(any("already shows his words" in e for e in errors_of(plan)))

    def test_a_plan_without_cards_is_unchanged(self):
        self.assertEqual(errors_of(base_plan()), errors_of({**base_plan(), "fact_cards": []}))
        self.assertEqual(card_errors(base_plan()), [])


if __name__ == "__main__":
    unittest.main()
