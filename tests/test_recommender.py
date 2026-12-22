"""Tests for the matching engine. Run from the project folder with:

    python -m unittest discover tests
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import recommender  # noqa: E402
from build_site import pick_expansions  # noqa: E402
from recommender import Recommender, load_bgg, load_own, load_phrases, passes  # noqa: E402


def game(name, traits, weight=2.0, time=30, players=(2, 4), series=()):
    kinds = {t: "theme" if t.startswith("theme") else "mechanism" for t in traits}
    return {"id": name, "name": name, "year": 2020, "min_players": players[0],
            "max_players": players[1], "playing_time": time, "weight": weight, "traits": kinds,
            "series": list(series)}


def names(result):
    return [pick["game"]["name"] for pick in result["picks"]]


class EngineTests(unittest.TestCase):
    def engine(self, *games):
        # Filler games make the traits under test reasonably rare.
        filler = [game(f"Filler {i}", [f"other {i}"]) for i in range(20)]
        return Recommender(list(games) + filler)

    def search(self, engine, *titles, **options):
        return engine.recommend([engine.find(t) for t in titles], **options)

    def test_game_matching_both_beats_game_matching_one(self):
        engine = self.engine(
            game("A", ["push", "cards"]), game("B", ["puzzle", "dice"]),
            game("Both", ["push", "puzzle"]), game("Only A", ["push", "cards"]))
        result = self.search(engine, "A", "B")
        self.assertFalse(result["shared"])
        self.assertEqual(names(result), ["Both", "Only A"])
        self.assertIn("push (like A)", result["picks"][0]["reason"])
        self.assertIn("puzzle (like B)", result["picks"][0]["reason"])
        self.assertIn("Doesn't share anything with B", result["picks"][1]["reason"])

    def test_a_little_in_common_is_still_shown_first(self):
        a = game("A", ["rare a", "rare b", "rare c", "rare d", "rare e", "drafting"])
        b = game("B", ["rare f", "rare g", "rare h", "rare i", "rare j", "drafting"])
        engine = self.engine(a, b, *[game(f"D{i}", ["drafting"]) for i in range(18)])
        result = self.search(engine, "A", "B")
        self.assertFalse(result["shared"])
        self.assertEqual(result["common_ground"], ["drafting", "rare a", "rare b", "rare f", "rare g"])

    def test_rare_trait_beats_common_trait(self):
        common = [game(f"C{i}", ["common"]) for i in range(8)]
        engine = self.engine(game("A", ["common", "rare"]), game("Rare", ["rare"]), *common)
        self.assertEqual(names(self.search(engine, "A"))[0], "Rare")

    def test_how_it_plays_beats_theme(self):
        engine = self.engine(game("A", ["push", "theme x"]), game("Theme", ["theme x"]),
                             game("Plays", ["push"]))
        self.assertEqual(names(self.search(engine, "A")), ["Plays", "Theme"])

    def test_shared_theme_alone_is_not_common_ground(self):
        engine = self.engine(game("A", ["push", "theme x"]), game("B", ["puzzle", "theme x"]))
        self.assertFalse(self.search(engine, "A", "B")["shared"])

    def test_shared_theme_does_not_drown_out_how_games_play(self):
        engine = self.engine(
            game("A", ["push", "theme x"]), game("B", ["puzzle", "theme x"]),
            game("Theme", ["theme x"]), game("Plays", ["push", "puzzle"]))
        self.assertEqual(names(self.search(engine, "A", "B")), ["Plays", "Theme"])

    def test_shared_trait_is_common_ground(self):
        engine = self.engine(game("A", ["co-op", "cards"]), game("B", ["co-op", "dice"]))
        result = self.search(engine, "A", "B")
        self.assertTrue(result["shared"])
        self.assertEqual(result["common_ground"], ["co-op"])

    def test_much_heavier_or_longer_games_rank_lower(self):
        engine = self.engine(game("A", ["push"]), game("Heavy", ["push"], weight=4.5),
                             game("Long", ["push"], time=240), game("Similar", ["push"]))
        result = self.search(engine, "A")
        self.assertEqual(names(result)[0], "Similar")
        reasons = {p["game"]["name"]: p["reason"] for p in result["picks"]}
        self.assertIn("more complex", reasons["Heavy"])

    def test_too_heavy_is_worse_than_too_light(self):
        engine = self.engine(game("A", ["push"], weight=3.0), game("Heavy", ["push"], weight=4.5),
                             game("Light", ["push"], weight=1.5))
        self.assertEqual(names(self.search(engine, "A")), ["Light", "Heavy"])

    def test_missing_details_do_not_break_scoring(self):
        engine = self.engine(game("A", ["push"], weight=None, time=None),
                             game("B", ["push"], weight=None, time=None), game("C", ["push"]))
        self.assertEqual(names(self.search(engine, "A")), ["B", "C"])

    def test_chosen_games_are_never_recommended_and_count_is_respected(self):
        engine = self.engine(*[game(f"G{i}", ["push"]) for i in range(9)])
        result = names(self.search(engine, "G0", "G1", count=5))
        self.assertEqual(len(result), 5)
        self.assertFalse({"G0", "G1"} & set(result))

    def test_one_series_cannot_fill_the_list(self):
        versions = [game(f"Version {i}", ["push"], series=["Same"]) for i in range(4)]
        engine = self.engine(game("A", ["push"]), *versions, game("Other", ["push"], weight=2.5))
        self.assertEqual(names(self.search(engine, "A")), ["Version 0", "Other"])

    def test_other_versions_of_a_chosen_game_are_not_recommended(self):
        engine = self.engine(game("A", ["push"], series=["Same"]), game("Other", ["push"]),
                             game("A Deluxe", ["push"], series=["Same"]))
        self.assertEqual(names(self.search(engine, "A")), ["Other"])

    def test_shared_detail_alone_is_not_common_ground(self):
        a, b = game("A", ["push", "first player"]), game("B", ["puzzle", "first player"])
        a["traits"]["first player"] = b["traits"]["first player"] = "detail"
        self.assertFalse(self.search(self.engine(a, b), "A", "B")["shared"])

    def test_game_without_traits(self):
        engine = self.engine(game("Empty", []), game("A", ["push"]))
        self.assertEqual(names(self.search(engine, "Empty")), [])

    def test_filters(self):
        sample = game("A", ["push"], weight=2.5, time=60, players=(2, 4))
        self.assertTrue(passes(sample, players=(3, 4), max_time=60, complexity="medium"))
        self.assertFalse(passes(sample, players=(5, 99)))
        self.assertFalse(passes(sample, players=(1, 1)))
        self.assertFalse(passes(sample, max_time=30))
        self.assertFalse(passes(sample, complexity="light"))
        self.assertFalse(passes(game("B", [], time=None), max_time=30))

    def test_find_ignores_accents_punctuation_and_case(self):
        engine = self.engine(game("Azul: Summer", []), game("Azul", []), game("Bärenpark", []))
        self.assertEqual(engine.find("AZUL!")["name"], "Azul")
        self.assertEqual(engine.find("barenpark")["name"], "Bärenpark")
        self.assertEqual(engine.find("azul s")["name"], "Azul: Summer")
        self.assertIsNone(engine.find("Nothing"))
        self.assertIsNone(engine.find("!"))


class RulebookTraitTests(unittest.TestCase):
    def build(self, *shared):
        """A chosen game with two rulebook traits, and two alike matches. Only one was checked."""
        def make(name, extra=()):
            made = game(name, ["push-your-luck"] + (["only here"] if name == "Chosen" else []))
            made["traits"].update(dict.fromkeys(extra, "rulebook"))
            made["checked"] = bool(extra) or name == "Checked"
            return made
        games = [make("Chosen", ["stop or risk it all", "chains"]), make("Checked", shared), make("Not checked")]
        others = [make(f"Read {i}", ["something else"]) for i in range(5)]
        return Recommender(games + others + [game(f"Filler {i}", [f"other {i}"]) for i in range(20)])

    def scores(self, *shared):
        engine = self.build(*shared)
        result = engine.recommend([engine.find("Chosen")], count=20)
        return {pick["game"]["name"]: pick["score"] for pick in result["picks"]}

    def test_sharing_a_rulebook_trait_lifts_a_game(self):
        scores = self.scores("chains")
        self.assertGreater(scores["Checked"], scores["Not checked"])

    def test_not_sharing_one_never_counts_against_a_game(self):
        scores = self.scores()
        self.assertEqual(scores["Checked"], scores["Not checked"])
        self.assertGreaterEqual(self.scores("something else")["Checked"], scores["Not checked"])

    def test_the_more_exact_trait_is_shown(self):
        engine = self.build("stop or risk it all")
        result = engine.recommend([engine.find("Chosen")], count=20)
        self.assertNotIn("push-your-luck", result["common_ground"])
        matched = {pick["game"]["name"]: pick["matched"] for pick in result["picks"]}
        self.assertEqual(matched["Checked"], ["stop or risk it all"])
        self.assertEqual(matched["Not checked"], ["push-your-luck"])

    def test_only_approved_profiles_and_rulebook_traits_are_added(self):
        def profile(number, approved):
            return {"id": number, "approved": approved, "traits": ["losing points for gaps", "deduction"]}
        games = [{"id": 1, "traits": {}, "checked": False}, {"id": 2, "traits": {}, "checked": False}]
        recommender.add_profiles(games, [profile(1, True), profile(2, False)])
        self.assertEqual(games[0], {"id": 1, "traits": {"losing points for gaps": "rulebook"}, "checked": True})
        self.assertEqual(games[1], {"id": 2, "traits": {}, "checked": False})


class MainFeatureTests(unittest.TestCase):
    def test_a_main_feature_counts_for_more(self):
        games = [game("Mine", ["trading", "routes"]), game("Trader", ["trading", "x"]), game("Builder", ["routes", "y"])]
        for feature, best in (("trading", "Trader"), ("routes", "Builder")):
            games[0]["main"] = [feature]
            self.assertEqual(names(Recommender(games).recommend([games[0]]))[0], best)

    def test_the_list_is_tidy(self):
        rows = recommender.read_phrase_book(recommender.MAIN_FEATURES_FILE)
        self.assertEqual({row["Approved"] for row in rows} - {"yes", "no"}, set())
        self.assertEqual(len({row["BGG number"] for row in rows}), len(rows))
        if recommender.BGG_FILE.exists():
            games = {g["id"]: g for g in load_bgg()}
            for number, features in recommender.load_main_features().items():
                self.assertIn(len(features), (2, 3, 4), number)
                self.assertEqual(games[number]["main"], features)  # every feature is one the game has


class DataTests(unittest.TestCase):
    def load(self, **details):
        record = {"id": 7, "name": "X", "year": 2020, "min_players": 1, "max_players": 2,
                  "best_players": [], "playing_time": 30, "weight": 2.0, "rank": 1, "rating": 8.0,
                  "bayes_rating": 7.0, "mechanics": ["Dice Rolling"], "categories": ["Animals"],
                  "designers": [], "families": [], "groups": [], **details}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "games.json"
            path.write_text(json.dumps({"games": [record]}))
            return load_bgg(path)[0]

    def test_both_sources_give_the_same_format(self):
        bgg = self.load(families=["Game: X", "Game: Werewolf / Mafia"])
        self.assertEqual(bgg["traits"], {"animal theme": "theme", "dice": "mechanism"})
        self.assertEqual(bgg["series"], ["Game: X"])
        own = load_own()
        self.assertEqual(set(bgg), set(own[0]))
        self.assertEqual(len({g["id"] for g in own}), len(own))
        kinds = {kind for g in own for kind in g["traits"].values()}
        self.assertLessEqual(kinds, set(recommender.KIND_STRENGTH))


    def test_versions_need_the_same_title_and_a_shared_designer(self):
        names = ["Boats", "Boats: The Sequel", "Boats (Second Edition)", "Boats", "Star Wars: One", "Star Wars: Two"]
        games = [{**game(name, []), "id": number, "series": []} for number, name in enumerate(names)]
        recommender.link_versions(games, {0: ["Ann"], 1: ["Ann", "Bob"], 2: ["Bob"], 3: ["Cat"], 4: ["Ann"], 5: ["Ann"]})
        self.assertEqual([len(g["series"]) for g in games], [1, 1, 1, 0, 0, 0])

    def test_only_approved_extra_tags_are_used(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tags.csv"
            path.write_text("BGG number,Game,Tag,Use,Why\n7,X,engine building,Yes,\n8,Y,engine building,check,\n")
            self.assertEqual(recommender.load_extra_tags(path), {7: {"engine building": "mechanism"}})

    def test_extra_tags_list_is_tidy(self):
        rows = recommender.read_phrase_book(recommender.EXTRA_TAGS_FILE)
        self.assertEqual({row["Use"] for row in rows} - {"yes", "no", "check"}, set())
        self.assertEqual(len({(row["BGG number"], row["Tag"]) for row in rows}), len(rows))

    def test_left_out_games_are_not_loaded(self):
        with self.assertRaises(IndexError):
            self.load(id=next(iter(recommender.LEFT_OUT)))

    def test_duplicates_count_once_and_new_labels_still_work(self):
        traits = self.load(mechanics=["Dice Rolling", "Deduction", "Brand New Thing"],
                           categories=["Dice", "Deduction", "Print & Play", "New Theme"])["traits"]
        self.assertEqual(traits, {"dice": "mechanism", "deduction": "mechanism",
                                  "Brand New Thing": "mechanism", "New Theme": "theme"})

    def test_groups_in_the_phrase_book_become_traits(self):
        traits = self.load(mechanics=["Ladder Climbing"], groups=[
            "Card Games: Climbing", "Card Games: Shedding / Stops", "Mechanism: Something Else"],
            categories=[])["traits"]
        self.assertEqual(traits, {"beating the last cards played": "mechanism",
                                  "emptying your hand first": "mechanism"})

    def test_only_worthwhile_expansions_are_listed(self):
        def add_on(name, ratings=500):
            return {"id": 1, "name": name, "year": 2020, "ratings": ratings}
        good = [add_on(f"Good {i}") for i in range(7)] + [add_on("X: Adventuring Party")]
        records = [
            {"id": 1, "expansions": [add_on("X: Promo Card"), add_on("X Fan-Kit"), *good]},
            {"id": 2, "expansions": [add_on("Hardly known", 5)]},
            {"id": 3, "expansions": good[-1:]}]
        listed = pick_expansions(records)
        self.assertEqual([name for _, name, _ in listed[1]], [f"Good {i}" for i in range(5)])
        self.assertNotIn(2, listed)
        self.assertEqual(listed[3], [[1, "X: Adventuring Party", 2020]])

    def test_phrase_book_has_no_clashes(self):
        """Only labels that truly mean the same may share a phrase."""
        same = {}
        for label, (phrase, kind) in load_phrases().items():
            if phrase:
                self.assertIn(kind, recommender.KIND_STRENGTH, label)
                same.setdefault(recommender.simplify(phrase), []).append((label, phrase, kind))
        merged = {tuple(sorted(row[0] for row in rows)) for rows in same.values() if len(rows) > 1}
        self.assertEqual(merged, {("Dice", "Dice Rolling"), ("Real-Time", "Real-time"),
                                  ("Card Games: Climbing", "Ladder Climbing"),
                                  ("Card Games: Lane Battler", "Lane Battler"),
                                  ("Flicking", "Mechanism: Finger Flicking Games"),
                                  ("Hidden Movement", "Mechanism: Hidden Movement"),
                                  ("Legacy Game", "Mechanism: Legacy"),
                                  ("Mechanism: Tower Stacking", "Stacking and Balancing")})
        for rows in same.values():
            self.assertEqual(len({row[1:] for row in rows}), 1, rows)
        # A phrase we also use for our own tags must be the same kind of trait.
        ours = {t: kind for g in load_own() for t, kind in g["traits"].items()}
        for phrase, kind in load_phrases().values():
            self.assertEqual(ours.get(phrase, kind), kind, phrase)

    def test_explanations_are_short_and_only_used_when_we_are_sure(self):
        for row in recommender.read_phrase_book():
            self.assertLessEqual(len(row["Explanation"]), 220, row["BGG label"])
            if row["Note"].startswith("Please check"):
                self.assertEqual(row["Explanation"], "", row["BGG label"])

    def test_phrase_book_covers_every_bgg_label(self):
        if not recommender.BGG_FILE.exists():
            self.skipTest("BGG's data isn't on this computer")
        records = json.loads(recommender.BGG_FILE.read_text(encoding="utf-8"))["games"]
        labels = {name for r in records for name in r["mechanics"] + r["categories"]}
        self.assertEqual(labels - set(load_phrases()), set())


class BriefSearchTests(unittest.TestCase):
    """The searches in the brief, checked against our own hand-tagged games."""

    @classmethod
    def setUpClass(cls):
        cls.engine = Recommender(load_own())

    def top(self, *titles, count=5):
        result = self.engine.recommend([self.engine.find(t) for t in titles], count=count)
        return [pick["game"] for pick in result["picks"]]

    def test_flip_7_and_sagrada(self):
        top = self.top("Flip 7", "Sagrada")
        # One place can go to a placement puzzle like Azul, which shares rulebook traits with Sagrada.
        self.assertGreaterEqual(sum("push-your-luck" in g["traits"] for g in top), 4)
        self.assertLessEqual({"push-your-luck", "puzzly choices"}, set(top[0]["traits"]))

    def test_trading_means_trading_between_players(self):
        traits = self.engine.find("Splendor")["traits"]
        self.assertNotIn("trading between players", traits)
        self.assertIn("trading between players", self.engine.find("Catan")["traits"])

    def test_wingspan(self):
        top = self.top("Wingspan")
        self.assertTrue(all("engine building" in g["traits"] for g in top))
        self.assertGreaterEqual(sum("nature theme" in g["traits"] for g in top), 2)

    def test_codenames(self):
        self.assertGreaterEqual(
            sum(bool({"word play", "party fun"} & set(g["traits"])) for g in self.top("Codenames")), 4)

    def test_gloomhaven_and_spirit_island(self):
        top = self.top("Gloomhaven", "Spirit Island")
        self.assertGreaterEqual(sum("co-operative play" in g["traits"] for g in top), 4)

    def test_azul_and_patchwork(self):
        top = self.top("Azul", "Patchwork")
        self.assertTrue(all("puzzly choices" in g["traits"] and g["weight"] < 2.5 for g in top))


if __name__ == "__main__":
    unittest.main()
