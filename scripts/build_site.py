"""Package the game data for the website.

    python scripts/build_site.py               BGG's data if we have it, or our own
    python scripts/build_site.py --data own    always use our own data

It writes docs/data/games.js, which the website reads. The matching settings
come from recommender.py, so there's only one place to change them.

It also writes tests/engine_expected.js. Open tests/engine_check.html to check
that the website's engine gives exactly the same answers as the Python one.
"""

import argparse
import json
import re
from datetime import date

import recommender
from fetch_bgg import PLAY_GROUPS
from recommender import (BGG_FILE, ROOT, Recommender, load_bgg, load_own, read_new_traits,
                         read_phrase_book)

SITE_DATA = ROOT / "docs" / "data" / "games.js"
SITE_EXPANSIONS = ROOT / "docs" / "data" / "expansions.js"
EXPECTED = ROOT / "tests" / "engine_expected.js"

# Which expansions to list for each game: the best known, without the extras.
MOST_EXPANSIONS = 5
FEWEST_RATINGS = 100
JUST_EXTRAS = re.compile(
    r"\b(promos?|promotional|fan|fan-designed|goodie|adventskalender|advent|bonus\w*|stickers?|"
    r"sleeves?|playmat|inserts?|calendar|kickstarter|upgrade|brettspiel\w*|spielbox)\b", re.IGNORECASE)
SETTINGS = ("KIND_STRENGTH", "MAIN_FEATURE", "MINOR_KINDS", "SERIES_LIMIT", "SHARED_BOOST", "WORST_MATCH_SHARE", "FOCUS_SHARE",
            "SHARED_ENOUGH", "WEIGHT_PENALTY", "HEAVIER_PENALTY", "TIME_PENALTY",
            "LIGHT_UP_TO", "HEAVY_FROM", "SAID_BETTER")
FILTERS = (
    {},
    {"players": [2, 2]},
    {"players": [5, 999], "max_time": 60},
    {"complexity": "medium"},
    {"complexity": "heavy", "count": 5},
)


def glossary(traits, source):
    """For the pop-outs: {phrase: [explanation, BGG's label or labels]}."""
    entries = {trait: [text, []] for trait, text in read_new_traits().items() if trait in traits}
    for row in read_phrase_book():
        phrase = row["What visitors see"].strip()
        if phrase in traits:
            entry = entries.setdefault(phrase, ["", []])
            entry[0] = entry[0] or row["Explanation"].strip()
            if source == "bgg" and row["BGG label"]:
                # Families look like "Mechanism: Roll-and-Write". Only show one if there's no other label.
                label = row["BGG label"]
                if not label.startswith(PLAY_GROUPS):
                    entry[1].append(label)
                elif not entry[1]:
                    entry[1].append(label.split(": ")[1])
    return {phrase: entry for phrase, entry in entries.items() if any(entry)}


def pack(games, source):
    """Each trait is listed once and games refer to it by number, to save space."""
    traits = []
    numbers = {}
    series = {}
    packed = []
    for game in games:
        for trait in game["traits"].items():
            if trait not in numbers:
                numbers[trait] = len(traits)
                traits.append(trait)
        packed.append([
            game["id"], game["name"], game["year"], game["min_players"], game["max_players"],
            game["playing_time"], game["weight"], [numbers[t] for t in game["traits"].items()],
        ])
        if game["series"]:
            packed[-1].append([series.setdefault(name, len(series)) for name in game["series"]])
    return {
        "source": source,
        "built": date.today().isoformat(),
        "settings": {name: getattr(recommender, name) for name in SETTINGS},
        "traits": traits,
        "glossary": glossary({label for label, _ in traits}, source),
        "games": packed,
        "checked": [game["id"] for game in games if game["checked"]],
        "main": [[game["id"], [numbers[t, game["traits"][t]] for t in game["main"]]] for game in games if game["main"]],
    }


def pick_expansions(records):
    """{game id: [[id, name, year], ...]} for games that have any worth listing."""
    chosen = {}
    for record in records:
        worthwhile = [[e["id"], e["name"], e["year"]] for e in record["expansions"]
                      if e["ratings"] >= FEWEST_RATINGS and not JUST_EXTRAS.search(e["name"])]
        if worthwhile:
            chosen[record["id"]] = worthwhile[:MOST_EXPANSIONS]
    return chosen


def expected_results(games):
    """A spread of searches with the Python engine's answers."""
    engine = Recommender(games)
    sample = games[::max(1, len(games) // 40)]
    groups = [[g] for g in sample]
    groups += [list(pair) for pair in zip(sample, sample[7:])]
    groups += [list(three) for three in zip(sample, sample[5:], sample[11:])]
    checked = [g for g in games if g["checked"]]
    groups += [[g] for g in checked]
    groups += [list(pair) for pair in zip(checked, checked[3:])]
    groups += [list(pair) for pair in zip(checked, sample)]  # one checked, one not
    results = []
    for number, chosen in enumerate(groups):
        filters = FILTERS[number % len(FILTERS)]
        answer = engine.recommend(chosen, **filters)
        results.append({
            "chosen": [g["id"] for g in chosen],
            "filters": filters,
            "shared": answer["shared"],
            "common_ground": answer["common_ground"],
            "picks": [[p["game"]["id"], p["score"], p["matched"], p["reason"]]
                      for p in answer["picks"]],
        })
    return results


def write_script(path, name, data):
    """A .js file rather than .json, so the page also works by double-clicking it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path.write_text(f"window.{name}={text};\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description="Package the game data for the website.")
    parser.add_argument("--data", choices=("bgg", "own"),
                        default="bgg" if BGG_FILE.exists() else "own")
    source = parser.parse_args().data
    games = load_bgg() if source == "bgg" else load_own()
    write_script(SITE_DATA, "GAME_DATA", pack(games, source))
    records = json.loads(BGG_FILE.read_text(encoding="utf-8"))["games"] if source == "bgg" else []
    write_script(SITE_EXPANSIONS, "EXPANSIONS", pick_expansions(records))
    write_script(EXPECTED, "EXPECTED", expected_results(games))
    print(f"Packaged {len(games)} games from {'BGG' if source == 'bgg' else 'our own data'}: "
          f"{SITE_DATA.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
