"""Print recommendations so they can be checked by eye.

    python scripts/try_searches.py                        the list in tests/searches.txt
    python scripts/try_searches.py "Flip 7" "Sagrada"     your own search
    python scripts/try_searches.py --data own             use our own data, not BGG's
"""

import argparse
import sys

from recommender import BGG_FILE, ROOT, Recommender, load_bgg, load_own


def show(engine, titles, count, expected=""):
    print("=" * 72)
    print(" + ".join(titles))
    if expected:
        print(f"Should mostly be: {expected}")
    chosen = [engine.find(title) for title in titles]
    unknown = [title for title, game in zip(titles, chosen) if game is None]
    if unknown:
        print(f"Not in our data yet: {', '.join(unknown)}")
    chosen = [game for game in chosen if game]
    if not chosen:
        return
    result = engine.recommend(chosen, count=count)
    heading = "In common" if result["shared"] else "Little in common, so anything shared, then a blend of"
    if len(chosen) == 1:
        heading = "Plays with"
    print(f"{heading}: {', '.join(result['common_ground'])}\n")
    for number, pick in enumerate(result["picks"], start=1):
        game = pick["game"]
        print(f"{number:>2}. {game['name']} ({game['year']})  complexity {game['weight']}, "
              f"{game['playing_time']} min  [score {pick['score']:.2f}]")
        print(f"    {pick['reason']}")
    print()


def main():
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Print recommendations to check by eye.")
    parser.add_argument("titles", nargs="*", help="games you like, each in quotes")
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--data", choices=("bgg", "own"),
                        default="bgg" if BGG_FILE.exists() else "own")
    options = parser.parse_args()

    engine = Recommender(load_bgg() if options.data == "bgg" else load_own())
    source = "BGG data" if options.data == "bgg" else "our own hand-tagged data"
    print(f"Using {source}: {len(engine.games)} games\n")
    if options.titles:
        show(engine, options.titles, options.count)
        return
    for line in (ROOT / "tests" / "searches.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            games, _, expected = line.partition(" | ")
            show(engine, [g.strip() for g in games.split(" + ")], options.count, expected.strip())


if __name__ == "__main__":
    main()
