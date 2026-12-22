"""Checks for the "Games like..." pages."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from recommender import Recommender  # noqa: E402
from build_pages import ADDRESS, PAGES, PICKS, SITEMAP, also_has, choose, compare, make_index, make_page, slugs  # noqa: E402

BAD = '<script>alert("x")</script> & Co'


def game(number, name="Plain", **changes):
    made = {"id": number, "name": name, "year": 2020, "min_players": 2, "max_players": 4, "playing_time": 60,
            "weight": 2.0, "series": [], "traits": {"engine building": "mechanism", "dice": "mechanism", "hand management": "mechanism",
                                    "solo play": "style", "nature theme": "theme"}}
    return {**made, **changes}


def build(name="Plain", score=0.7, profile=None):
    main = game(1, name)
    picks = [{"game": game(n, f"{name} {n}"), "score": score, "matched": ["engine building"]} for n in range(2, 12)]
    games = [main, *(p["game"] for p in picks)]
    answer = {"picks": picks, "common_ground": ["engine building", "nature theme"]}
    return make_page(main, answer, {1: profile} if profile else {}, slugs(games), {1, 2},
                     {**dict.fromkeys(main["traits"], 1), "engine building": 2}, {"engine building": BAD})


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

    def test_thin_games_and_repeated_versions_get_no_page(self):
        def answer(first, other=None):
            return {"picks": [{"game": other or game(n), "score": 0.9} for n in range(first, first + PICKS)]}
        few = {"dice": "mechanism", "solo play": "style"}
        games = [game(1, series=["A"]), game(2, series=["A"]), game(3, series=["A"]), game(4, traits=few), game(5)]
        answers = {1: answer(10), 2: answer(11), 3: answer(30), 4: answer(10), 5: answer(10, game(9, traits=few))}
        self.assertEqual([g["id"] for g in choose(games, answers, {})], [1, 3])

    def test_sharing_plenty_of_ways_of_playing_earns_a_page(self):
        ways = {name: "mechanism" for name in ("a", "b", "c", "d")}
        for traits, score, count in ((ways, 0.3, 1), (ways, 0.2, 0), ({**ways, "d": "style"}, 0.3, 0)):
            picks = [{"game": game(n, traits=traits), "score": score} for n in range(2, 2 + PICKS)]
            self.assertEqual(len(choose([game(1, traits=traits)], {1: {"picks": picks}}, {})), count)

    def test_what_a_match_also_has(self):
        main = game(1)
        pick = game(2, traits={**main["traits"], "auctions": "mechanism", "space theme": "theme", "light": "detail"})
        self.assertEqual(also_has(Recommender([main, pick]), pick, main), ["auctions", "space theme"])
        self.assertEqual(also_has(Recommender([main, pick]), main, pick), [])

    def test_index_page(self):
        games = [game(1, "The Crew"), game(2, "Azul"), game(3, "7 Wonders"), game(4, BAD), game(5, "Éclair")]
        page = make_index(games, slugs(games))
        self.assertEqual(re.findall(r"<summary>(\S+)", page), ["0–9", "A", "C", "E", "S"])
        self.assertEqual(len(re.findall(r'<li><a href="[a-z0-9-]+\.html">', page)), 5)
        self.assertEqual(len(re.findall("<script", page)), 1)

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


@unittest.skipUnless(SITEMAP.exists(), "the full set of pages hasn't been made")
class FullSetTests(unittest.TestCase):
    """Reads every page in docs/games-like/."""

    @classmethod
    def setUpClass(cls):
        cls.pages = {p.stem: p.read_text(encoding="utf-8") for p in PAGES.glob("*.html")}
        cls.index = cls.pages.pop("index")

    def test_every_page_is_complete(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                self.assertEqual(page.count('<article class="card">'), PICKS)
                self.assertEqual(page.count('class="matched"'), PICKS)
                self.assertEqual(page.count("https://boardgamegeek.com/boardgame/"), PICKS + 1)
                self.assertIn('alt="Powered by BGG"', page)
                self.assertIn("default-src 'none'", page)
                self.assertEqual(page.count("<script"), 1)
                self.assertNotIn("noindex", page)
                self.assertIn(f'<link rel="canonical" href="{ADDRESS}/games-like/{name}">', page)
                self.assertTrue(page.endswith("</html>\n"))
                self.assertIsNone(re.search(r"\bNone\b(?=</li>|</span>| min| player)|<li></li>|<p></p>", page))

    def test_every_link_and_pop_out_works(self):
        for name, page in {**self.pages, "index": self.index}.items():
            with self.subTest(page=name):
                for link in re.findall(r'(?:href|src|srcset)="(?!https://)([^"#]+)', page):
                    if link.startswith("../"):
                        self.assertTrue((PAGES / link).exists(), link)
                    elif link != "index.html":
                        self.assertIn(link.removesuffix(".html"), self.pages)
                ids = re.findall(r'\bid="([^"]+)"', page)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertLessEqual(set(re.findall('popovertarget="([^"]+)"', page)), set(ids))

    def test_titles_and_descriptions_are_all_different(self):
        for pattern in (r"<title>(.*?)</title>", r'<meta name="description" content="(.*?)">'):
            found = [re.search(pattern, page)[1] for page in self.pages.values()]
            self.assertEqual(len(found), len(set(found)))

    def test_index_and_sitemap_list_every_page_once(self):
        self.assertEqual(sorted(re.findall(r'<li><a href="([^"]+)\.html"', self.index)), sorted(self.pages))
        links = re.findall("<loc>(.*?)</loc>", SITEMAP.read_text(encoding="utf-8"))
        self.assertEqual(sorted(links), sorted([f"{ADDRESS}/", f"{ADDRESS}/games-like/"]
                                               + [f"{ADDRESS}/games-like/{name}" for name in self.pages]))


if __name__ == "__main__":
    unittest.main()
