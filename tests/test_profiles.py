"""Checks that every rulebook profile is complete and uses only approved traits."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from recommender import read_phrase_book  # noqa: E402
from show_profiles import PROFILES, SCALES, TEXTS, load_profiles, read_new_traits  # noqa: E402

FIELDS = {"id", "name", "turn", "traits", "confidence", "rulebook", "approved", *SCALES, *TEXTS}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.known = {row["What visitors see"] for row in read_phrase_book()} - {""}
        self.new = read_new_traits()

    def test_new_traits_are_explained_and_not_already_in_the_phrase_book(self):
        self.assertTrue(all(self.new.values()))
        self.assertEqual(set(self.new) & self.known, set())

    def test_profiles_are_complete(self):
        self.assertTrue(load_profiles())
        for profile in load_profiles():
            with self.subTest(profile["name"]):
                self.assertEqual(set(profile), FIELDS)
                self.assertTrue((PROFILES / f'{profile["id"]}.json').exists())
                self.assertEqual(len(profile["traits"]), len(set(profile["traits"])))
                self.assertEqual(set(profile["traits"]) - self.known - set(self.new), set())
                self.assertTrue(all(profile[scale] in range(1, 6) for scale in SCALES))
                self.assertIn(profile["confidence"], ("high", "medium", "low"))
                self.assertTrue(all(profile[text].strip() for text in TEXTS))


if __name__ == "__main__":
    unittest.main()
