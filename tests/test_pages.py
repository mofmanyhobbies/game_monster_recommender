"""Checks for the "Games like..." pages."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_pages import compare, make_page, slugs  # noqa: E402

BAD = '<script>alert("x")</script> & Co'


def game(number, name="Plain", **changes):
    made = {"id": number, "name": name, "year": 2020, "min_players": 2, "max_players": 4, "playing_time": 60,
            "weight": 2.0, "traits": {"engine building": "mechanism", "nature theme": "theme"}}
    return {**made, **changes}


def build(name="Plain", score=0.7, profile=None):
    main = game(1, name)
    picks = [{"game": game(n, f"{name} {n}"), "score": score, "matched": ["engine building"]} for n in range(2, 12)]
    games = [main, *(p["game"] for p in picks)]
    answer = {"picks": picks, "common_ground": ["engine building", "nature theme"]}
    return make_page(main, answer, {1: profile} if profile else {}, slugs(games), {1, 2},
                     {"engine building": 2, "nature theme": 1}, {"engine building": BAD})


class PageTests(unittest.TestCase):
    def test_names_and_profiles_can_never_be_run_as_code(self):
        page, _ = build(BAD, profile={"turn": BAD, "key_decision": BAD, "tension": BAD})
        self.assertEqual(len(re.findall("<script", page)), 1)  # only the description for search engines
        self.assertNotIn('alert("x")</script>', page)
        self.assertIn("default-src 'none'", page)

    def test_only_strong_pages_are_listed(self):
        profile = {"turn": "a", "key_decision": "b", "tension": "c"}
        for score, has, listed in ((0.7, None, True), (0.4, None, False), (0.4, profile, True), (0.2, profile, False)):
            page, answer = build(score=score, profile=has)
            self.assertEqual(answer, listed)
            self.assertEqual('content="noindex"' in page, not listed)

    def test_every_pop_out_button_has_one_pop_out(self):
        page, _ = build()
        self.assertEqual(set(re.findall('popovertarget="([^"]+)"', page)), {"tip-engine-building"})
        self.assertEqual(page.count('id="tip-engine-building"'), 1)
        self.assertNotIn("tip-nature-theme", page)  # we have no explanation for it here

    def test_bgg_is_credited_and_every_game_links_to_it(self):
        page, _ = build()
        self.assertIn('alt="Powered by BGG"', page)
        for number in range(1, 12):
            self.assertIn(f'https://boardgamegeek.com/boardgame/{number}"', page)

    def test_links_only_go_to_pages_that_exist(self):
        page, _ = build()
        self.assertEqual(re.findall(r'href="(plain[^"]*)"', page), ["plain-2.html"])

    def test_file_names_are_safe_and_different(self):
        names = slugs([game(1, "Dune"), game(2, "Dune"), game(3, "Brass: Lancashire"), game(4, "Señor's Café & Bar"), game(5, "花見")])
        self.assertEqual(list(names.values()), ["dune", "dune-2", "brass-lancashire", "senors-cafe-and-bar", "5"])

    def test_comparison(self):
        self.assertEqual(compare(game(2, weight=3.0, playing_time=30, max_players=6), game(1)),
                         "Compared with Plain, it is more complex, quicker and plays up to 6.")
        self.assertEqual(compare(game(2, max_players=5), game(1)), "Compared with Plain, it plays up to 5.")
        self.assertEqual(compare(game(2), game(1)), "Similar to Plain in length and complexity.")


if __name__ == "__main__":
    unittest.main()
