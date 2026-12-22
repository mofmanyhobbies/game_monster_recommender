"""The matching engine: finds games that play like the ones you name.

It works in four steps:
  1. Describe every game as a set of traits. Rarer traits are worth more, and
     how a game plays is worth more than its theme.
  2. Find what the chosen games have in common, or blend their most
     distinctive traits if they share nothing important.
  3. Score every other game by how well it reflects EACH chosen game. The
     worst-reflected one counts most, so matching only one game ranks low.
  4. Explain each pick from the traits it shares.

The engine never looks at where the data came from. Each source (BGG, or our
own layer) has a small loader that turns it into the same format, so one can
be swapped for another.

Only some games have a rulebook profile ("checked" games). For the rest we
don't know whether a rulebook trait applies. So sharing one lifts a game, but
not sharing one never counts against it. For those games we also list the main
features, what the game is really about, and those count for more.
"""

import csv
import json
import re
import math
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BGG_FILE = ROOT / "data" / "games.json"
OWN_FILE = ROOT / "data" / "own" / "games.json"
PHRASES_FILE = ROOT / "data" / "own" / "phrases.csv"  # our wording for BGG's labels
EXTRA_TAGS_FILE = ROOT / "data" / "own" / "extra_tags.csv"  # traits BGG has no label for
PROFILES = ROOT / "data" / "profiles"  # one file per game, written from its rulebook
RULEBOOK_TRAITS_FILE = ROOT / "data" / "own" / "rulebook_traits.csv"
MAIN_FEATURES_FILE = ROOT / "data" / "own" / "main_features.csv"  # what each game is really about

# ---------- Settings that change the results ----------
KIND_STRENGTH = {
    "rulebook": 2.0,    # from our rulebook profiles (Stage 4)
    "mechanism": 1.0,   # how the game works
    "style": 0.5,       # what sort of game it is, such as "party fun"
    "theme": 0.6,       # what it's about, such as "nature"
    "detail": 0.3,      # small rules, such as how turn order works
}
MINOR_KINDS = ("style", "theme", "detail")  # not enough to say two games play alike
MAIN_FEATURE = 2.0      # how many times more a game's main features count
SHARED_BOOST = 3.0      # extra importance for traits your games share
WORST_MATCH_SHARE = 0.65  # how much the least-reflected game decides the score
FOCUS_SHARE = 0.2       # how much to favour games without lots of unrelated traits
SHARED_ENOUGH = 0.2     # how much must be shared to count as common ground
WEIGHT_PENALTY = 0.08   # per complexity point outside your games' range
HEAVIER_PENALTY = 0.08  # extra for more complex games, growing with the size of the jump
TIME_PENALTY = 0.06     # each time the length doubles (or halves) outside it
# Don't show the first trait when the second, which is more exact, says it better.
SAID_BETTER = {"push-your-luck": "stop or risk it all"}
SERIES_LIMIT = 1        # most picks from one series, such as the Codenames games
# ------------------------------------------------------

LIGHT_UP_TO = 2.2       # complexity filter bands, as in the prototype
HEAVY_FROM = 3.3


# ---------- Loading data into one common format ----------
# Each game: id, name, year, min_players, max_players, playing_time, weight,
# traits as {label: kind}, series as a list of names, checked (True if it has an
# approved rulebook profile), and main as a list of its main features, if we've
# chosen them.

# Listed by BGG as games, but not something you can buy and play by itself.
LEFT_OUT = {
    15985,  # Blood Bowl: Living Rulebook
    345976,  # System Gateway (fan expansion for Android: Netrunner)
    18291,  # Unpublished Prototype
    21804,  # Traditional Card Games
}
NOT_A_SERIES = {"Game: Werewolf / Mafia"}  # many different games, not versions of one
# Brands used for many different games, so sharing the name doesn't make them versions of one.
BRANDS = {"starwars", "startrek", "thelordoftherings", "harrypotter", "agameofthrones", "thewitcher"}


def read_phrase_book(path=PHRASES_FILE):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def load_phrases(path=PHRASES_FILE):
    """Our phrase book: {BGG label: (what visitors see, kind)}.

    Labels given the same phrase count as one trait. A blank phrase leaves the
    label out. BGG's own data is never changed.
    """
    return {row["BGG label"]: (row["What visitors see"].strip(), row["Kind"].strip())
            for row in read_phrase_book(path) if row["BGG label"]}


def load_extra_tags(path=EXTRA_TAGS_FILE):
    """Our own tags for BGG's games: {BGG number: {tag: kind}}.

    Only rows marked "yes" are used. Each tag's kind comes from the phrase book.
    """
    kinds = {row["What visitors see"].strip(): row["Kind"].strip() for row in read_phrase_book()}
    tags = {}
    for row in read_phrase_book(path):
        if row["Use"].strip().lower() == "yes":
            tag = row["Tag"].strip()
            tags.setdefault(int(row["BGG number"]), {})[tag] = kinds[tag]
    return tags


def read_new_traits(path=RULEBOOK_TRAITS_FILE):
    """The approved rulebook traits and their explanations."""
    return {row["Trait"]: row["Explanation"] for row in read_phrase_book(path)}


def load_main_features(path=MAIN_FEATURES_FILE):
    """{BGG number: [its main features]}, for the rows marked "yes"."""
    return {int(row["BGG number"]): [trait.strip() for trait in row["Main features"].split(";")]
            for row in read_phrase_book(path) if row["Approved"].strip().lower() == "yes"}


def add_main_features(games, features=None):
    features = load_main_features() if features is None else features
    for game in games:
        game["main"] = [t for t in features.get(game["id"], ()) if t in game["traits"]]
    return games


def load_profiles(folder=PROFILES):
    found = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]
    return sorted(found, key=lambda p: (p["approved"], p["name"]))  # ones to check come first


def add_profiles(games, profiles=None):
    """Add the rulebook traits from approved profiles.

    A profile's ordinary traits aren't added. When we tried it, results got
    worse: BGG uses some of those labels in its own way, so a few extra ones
    on 20 games pulled in the wrong matches.
    """
    new_traits = read_new_traits()
    approved = {p["id"]: p for p in (load_profiles() if profiles is None else profiles) if p["approved"]}
    for game in games:
        if game["id"] in approved:
            game["checked"] = True
            for trait in approved[game["id"]]["traits"]:
                if trait in new_traits:
                    game["traits"][trait] = "rulebook"
    return games


def main_title(name):
    """The part before any subtitle or edition: "Cascadia: Rolling Hills" gives "cascadia"."""
    return simplify(re.split(r"[:(–]", name)[0]) or simplify(name)


def link_versions(games, designers):
    """Treat games with the same main title and a designer in common as one series.

    BGG doesn't always group a remake or sequel with the original. Different
    games that happen to share a title have different designers, so they stay
    apart. designers is {game id: names}.
    """
    groups = {}
    for game in games:
        title = main_title(game["name"])
        if title not in BRANDS:
            groups.setdefault(title, []).append(game)
    for title, group in groups.items():
        known = {g["id"]: set(designers[g["id"]]) - {"(Uncredited)"} for g in group}
        versions = [g for g in group
                    if any(known[g["id"]] & known[other["id"]] for other in group if other is not g)]
        for game in versions:
            game["series"] = [*game["series"], f"Same title: {title}"]
    return games


def load_bgg(path=BGG_FILE, phrases=None, extra_tags=None):
    phrases = load_phrases() if phrases is None else phrases
    extra_tags = load_extra_tags() if extra_tags is None else extra_tags
    games = []
    records = json.loads(Path(path).read_text(encoding="utf-8"))["games"]
    for record in records:
        if record["id"] in LEFT_OUT:
            continue
        labels = [(name, "mechanism") for name in record["mechanics"]]
        labels += [(name, "theme") for name in record["categories"]]
        traits = {}
        for name, usual_kind in labels:
            # A label BGG has added since is shown as it is.
            phrase, kind = phrases.get(name, (name, usual_kind))
            if phrase:
                traits.setdefault(phrase, kind)
        # BGG's families add more about how a game plays. Only those in our phrase book count.
        for name in record["groups"]:
            if name in phrases and phrases[name][0]:
                traits.setdefault(*phrases[name])
        traits.update(extra_tags.get(record["id"], {}))
        series = [name for name in record["families"] if name not in NOT_A_SERIES]
        games.append(common_format(record, record["id"], traits, series))
    games = link_versions(games, {r["id"]: r["designers"] or [] for r in records})
    return add_main_features(add_profiles(games))


def load_own(path=OWN_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    names = data["traits"]
    return add_main_features(add_profiles([
        common_format(record, record["bgg_id"],
                      {names[t]["label"]: names[t]["kind"] for t in record["traits"]})
        for record in data["games"]
    ]))


def common_format(record, game_id, traits, series=()):
    fields = ("name", "year", "min_players", "max_players", "playing_time", "weight")
    return {"id": game_id, **{field: record[field] for field in fields},
            "traits": traits, "series": list(series), "checked": False, "main": []}


def simplify(title):
    """'Bärenpark!' and 'barenpark' should count as the same title."""
    letters = unicodedata.normalize("NFKD", title.casefold())
    return "".join(c for c in letters if c.isalnum())


# ---------- The engine ----------

class Recommender:
    def __init__(self, games):
        self.games = games
        counts = Counter(trait for game in games for trait in game["traits"])
        self.rarity = {trait: math.log(len(games) / n) for trait, n in counts.items()}
        # Rulebook traits can only be rare or common among the games we've checked.
        checked = [game for game in games if game.get("checked")]
        self.rulebook = {t for g in checked for t, kind in g["traits"].items() if kind == "rulebook"}
        for trait in self.rulebook:
            self.rarity[trait] = math.log(len(checked) / counts[trait])

    def find(self, title):
        """The game with this title, or failing that one that starts with it."""
        wanted = simplify(title)
        if not wanted:
            return None
        starts_with = None
        for game in self.games:
            name = simplify(game["name"])
            if name == wanted:
                return game
            if starts_with is None and len(wanted) > 3 and name.startswith(wanted):
                starts_with = game
        return starts_with

    def value(self, game, trait):
        """How much a trait says about a game."""
        main = MAIN_FEATURE if trait in game.get("main", ()) else 1
        return self.rarity[trait] * KIND_STRENGTH[game["traits"][trait]] * main

    def ranked_traits(self, game, traits):
        return sorted(traits, key=lambda t: (-round(self.value(game, t), 9), t))

    def counted(self, traits, other):
        """Leave out rulebook traits the other game doesn't share: see the top of this file."""
        return [t for t in traits if t in other or t not in self.rulebook]

    def common_ground(self, chosen):
        """Returns (do they share enough to build on?, the traits to show).

        If they don't share enough, the list is whatever they do share, then
        the most distinctive traits of each game.
        """
        first = chosen[0]
        if len(chosen) == 1:
            return True, best_worded(self.ranked_traits(first, first["traits"]), chosen)
        shared = [t for t in first["traits"] if all(t in g["traits"] for g in chosen)]
        shared_value = sum(self.value(first, t) for t in shared)
        typical = sum(self.value(g, t) for g in chosen
                      for t in self.counted(g["traits"], shared)) / len(chosen)
        about_play = any(first["traits"][t] not in ("theme", "detail") for t in shared)
        if about_play and shared_value >= SHARED_ENOUGH * typical:
            return True, best_worded(self.ranked_traits(first, shared), chosen)
        blend = best_worded(self.ranked_traits(first, shared), chosen)
        for game in chosen:
            for trait in best_worded(self.ranked_traits(game, game["traits"]), chosen)[:2]:
                if trait not in blend:
                    blend.append(trait)
        return False, blend

    def importance(self, chosen, shared):
        """For each chosen game, how much each of its traits matters.

        Traits your games share are boosted. If the games have no real common
        ground, a shared style or theme (such as "family-friendly play") isn't
        boosted, or it would drown out how the games play.
        """
        tables = []
        for game in chosen:
            table = {}
            for trait in game["traits"]:
                others = sum(trait in g["traits"] for g in chosen) - 1
                about_play = game["traits"][trait] not in MINOR_KINDS
                boost = 0
                if others and (shared or about_play):
                    boost = SHARED_BOOST * others / (len(chosen) - 1)
                table[trait] = self.value(game, trait) * (1 + boost)
            tables.append(table)
        return tables

    def score(self, game, chosen, tables):
        """0 means nothing in common. Close to 1 means nearly everything."""
        coverage = []
        for table in tables:
            total = sum(table[t] for t in self.counted(table, game["traits"]))
            matched = sum(v for trait, v in table.items() if trait in game["traits"])
            coverage.append(matched / total if total else 0)
        average = sum(coverage) / len(coverage)
        score = WORST_MATCH_SHARE * min(coverage) + (1 - WORST_MATCH_SHARE) * average
        if not score:
            return 0

        wanted = {t for table in tables for t in table}
        everything = sum(self.value(game, t) for t in self.counted(game["traits"], wanted))
        related = sum(self.value(game, t) for t in game["traits"]
                      if t in wanted)
        focus = related / everything if everything else 0
        score *= 1 - FOCUS_SHARE + FOCUS_SHARE * focus

        jump = outside_range(game, chosen, "weight")
        score -= WEIGHT_PENALTY * jump
        if jump and game["weight"] > max(g["weight"] for g in chosen if g["weight"]):
            score -= HEAVIER_PENALTY * jump ** 2
        score -= TIME_PENALTY * outside_range(game, chosen, "playing_time", math.log2)
        return round(score, 9)  # so docs/engine.js breaks ties the same way

    def recommend(self, chosen, count=8, players=None, max_time=None, complexity=None):
        """Returns the common ground and the best matches for the chosen games."""
        shared, ground = self.common_ground(chosen)
        tables = self.importance(chosen, shared)
        chosen_ids = {g["id"] for g in chosen}
        scored = []
        for game in self.games:
            if game["id"] in chosen_ids or not passes(game, players, max_time, complexity):
                continue
            score = self.score(game, chosen, tables)
            if score > 0:
                scored.append((score, game))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
        return {
            "shared": shared,
            "common_ground": ground,
            "picks": [
                {"game": game, "score": round(score, 3), **self.explain(game, chosen, tables)}
                for score, game in limit_series(scored, count, chosen)
            ],
        }

    def explain(self, game, chosen, tables):
        """The traits a pick shares, and a sentence built only from them."""
        importance = {}
        for table in tables:
            for trait, value in table.items():
                if trait in game["traits"]:
                    importance[trait] = max(value, importance.get(trait, 0))
        ordered = sorted(importance, key=lambda t: (-round(importance[t], 9), t))
        ordered = best_worded(ordered, chosen)

        # Mention at least one trait from each chosen game it reflects.
        mentioned = []
        for table in tables:
            best = next((t for t in ordered if t in table), None)
            if best and best not in mentioned:
                mentioned.append(best)
        for trait in ordered:
            if len(mentioned) >= max(3, len(chosen)):
                break
            if trait not in mentioned:
                mentioned.append(trait)
        mentioned.sort(key=ordered.index)

        parts = []
        for trait in mentioned:
            sources = [g["name"] for g in chosen if trait in g["traits"]]
            credit = f" (like {join_words(sources)})" if len(sources) < len(chosen) else ""
            parts.append(trait + credit)
        reason = f"Has {join_words(parts)}{compare_weight(game, chosen)}."
        missing = [g["name"] for g, table in zip(chosen, tables)
                   if not any(t in game["traits"] for t in table)]
        if missing:
            reason += f" Doesn't share anything with {join_words(missing)}."
        return {"matched": mentioned, "reason": reason}


def best_worded(traits, chosen):
    """Drop a trait if a more exact one in the list covers every chosen game that has it."""
    def covered(trait):
        better = SAID_BETTER.get(trait)
        return better in traits and all(better in g["traits"] for g in chosen if trait in g["traits"])
    return [t for t in traits if not covered(t)]


def limit_series(scored, count, chosen):
    """The best picks, without letting one series fill the list.

    Other versions of the chosen games are left out. The website lists them
    separately, next to the expansions.
    """
    picks = []
    used = Counter({name: SERIES_LIMIT for game in chosen for name in game["series"]})
    for score, game in scored:
        if len(picks) == count:
            break
        if all(used[name] < SERIES_LIMIT for name in game["series"]):
            used.update(game["series"])
            picks.append((score, game))
    return picks


def outside_range(game, chosen, field, scale=float):
    """How far a game falls outside the range the chosen games cover."""
    known = [scale(g[field]) for g in chosen if g[field]]
    if not known or not game[field]:
        return 0
    value = scale(game[field])
    return max(min(known) - value, value - max(known), 0)


def compare_weight(game, chosen):
    known = [g["weight"] for g in chosen if g["weight"]]
    if not known or not game["weight"]:
        return ""
    if game["weight"] > max(known) + 0.5:
        return ", but is more complex"
    if game["weight"] < min(known) - 0.5:
        return ", but is simpler"
    return ", at a similar complexity"


def passes(game, players=None, max_time=None, complexity=None):
    """Apply the filters. players is a (fewest, most) range, such as (3, 4).

    A game with a missing detail is left out when that detail is filtered on.
    """
    if players:
        fewest, most = game["min_players"], game["max_players"]
        if not fewest or not most or most < players[0] or fewest > players[1]:
            return False
    if max_time and (not game["playing_time"] or game["playing_time"] > max_time):
        return False
    if complexity:
        weight = game["weight"]
        if not weight:
            return False
        band = "light" if weight <= LIGHT_UP_TO else "medium" if weight < HEAVY_FROM else "heavy"
        if band != complexity:
            return False
    return True


def join_words(words):
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"
