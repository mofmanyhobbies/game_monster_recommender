"""Make a readable page of the phrase book, to check the wording by eye.

    python scripts/show_phrases.py

It writes phrase-book.html in the project folder. The page is only for reading:
to change the wording, edit data/own/phrases.csv and run this again.
"""

import json
from collections import Counter, defaultdict
from html import escape

from recommender import BGG_FILE, NOT_A_SERIES, ROOT, load_own, read_phrase_book

PAGE = ROOT / "phrase-book.html"
KINDS = {
    "mechanism": ("How games play", "These count the most when matching."),
    "style": ("What sort of game it is", "These count about half as much."),
    "theme": ("What games are about", "These count a bit more than half as much."),
    "detail": ("Small rules", "These count the least, so minor rules don't drive the results."),
}
# Our own tags that have no identical phrase, and the nearest wording for BGG's labels.
NEAREST = {
    "drafting": "drafting from a shared display / pick-and-pass drafting",
    "deck building": "deck or bag building",
    "bag building": "deck or bag building",
    "roll-and-write": "writing on your own sheet",
    "campaign play": "scenarios or a campaign",
    "asymmetric factions": "different powers for each player",
    "polyomino puzzles": "fitting pieces onto a grid",
    "racing": "racing theme / a race to finish first",
    "conflict": "fighting / wargaming",
    "merchant theme": "economic strategy",
    "betting": "betting and bluffing",
    "role selection": "copying actions other players choose",
}
STYLE = """
:root { color-scheme: light dark; --line: light-dark(#d3e6e2, #28494d); --soft: light-dark(#456064, #a6c5c2); }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 1050px; margin: 0 auto; padding: 24px 18px 60px;
  background: light-dark(#fff, #0a1d20); color: light-dark(#10292d, #e6f6f3); }
h1 { margin: 0 0 8px; } h2 { margin: 44px 0 4px; } p { margin: 0 0 12px; max-width: 75ch; }
a { color: light-dark(#0b5a60, #5fe3d6); }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 15px; }
th, td { text-align: left; vertical-align: top; padding: 7px 14px 7px 0; border-bottom: 1px solid var(--line); }
th { font-size: 13px; color: var(--soft); }
td:nth-child(2) { font-weight: 600; } .plain td:nth-child(2) { font-weight: 400; }
.number { text-align: right; } .soft { color: var(--soft); font-size: 14px; }
tr { break-inside: avoid; }
"""


def table(headings, rows, css=""):
    def cells(tag, row):
        return "".join(f"<{tag}{' class=number' if isinstance(c, int) else ''}>"
                       f"{escape(f'{c:,}' if isinstance(c, int) else c)}</{tag}>" for c in row)
    body = "\n".join(f"<tr>{cells('td', row)}</tr>" for row in rows)
    return (f"<div class='scroll'><table class='{css}'><thead><tr>{cells('th', headings)}</tr></thead>"
            f"<tbody>{body}</tbody></table></div>")


def main():
    games = json.loads(BGG_FILE.read_text(encoding="utf-8"))["games"]  # best ranked first
    book = read_phrase_book()
    used, lists, families = defaultdict(list), defaultdict(set), defaultdict(list)
    for game in games:
        for field, name in (("mechanics", "Mechanic"), ("categories", "Category"), ("groups", "Family")):
            for label in game[field]:
                lists[label].add(name)
                if game["name"] not in used[label][-1:]:
                    used[label].append(game["name"])
        for family in game["families"]:
            families[family].append(game["name"])

    def row(entry):
        label = entry["BGG label"]
        return (label or "(our own tag)", entry["What visitors see"] or "(left out)", entry["Explanation"],
                " and ".join(sorted(lists[label])),
                len(used[label]), ", ".join(used[label][:3]))

    headings = ("BGG's label", "What visitors see", "Pop-out explanation", "BGG's list", "Games", "Best-ranked examples")
    sections = []

    def section(title, intro, content):
        sections.append((title, f"<h2 id='s{len(sections)}'>{escape(title)}</h2><p>{escape(intro)}</p>{content}"))

    check = [e for e in book if e["Note"].startswith("Please check")]
    section(f"Please check these first ({len(check)})",
            "I'm least sure of BGG's exact meaning here. They also appear in the lists below.",
            table(headings, map(row, check)))

    phrases = Counter(e["What visitors see"] for e in book if e["What visitors see"])
    shared = [e for e in book if phrases[e["What visitors see"]] > 1]
    both = [e for e in book if len(lists[e["BGG label"]]) > 1]
    section("Counted as one", "BGG has more than one label for each of these. A game with several only gets the tag once.",
            table(headings, map(row, sorted(shared, key=lambda e: e["What visitors see"]) + both)))

    for kind, (title, intro) in KINDS.items():
        entries = sorted((e for e in book if e["Kind"] == kind and e["What visitors see"]),
                         key=lambda e: e["BGG label"].casefold())
        section(f"{title} ({len(entries)})", intro, table(headings, map(row, entries)))

    section("Left out", "These describe the product, not how it plays, so they aren't shown or matched.",
            table(headings, [row(e) for e in book if not e["What visitors see"]]))

    ours = Counter(tag for game in load_own() for tag in game["traits"])
    pairs = [(tag, "Same wording" if tag in phrases else NEAREST.get(tag, "No match in BGG's labels"), count)
             for tag, count in ours.items()]
    pairs.sort(key=lambda p: (p[1] == "Same wording", not p[1].startswith("No match"), p[0]))
    section(f"Our own {len(ours)} tags", "How the tags on our 134 hand-tagged games compare with the wording above.",
            table(("Our tag", "Wording used for BGG's labels", "Our games"), pairs, "plain"))

    series = sorted((name.removeprefix("Game: "), len(members), ", ".join(dict.fromkeys(members)))
                    for name, members in families.items() if len(members) > 1 and name not in NOT_A_SERIES)
    section(f"Game families ({len(series)})",
            "BGG groups versions of the same game into families. Only one game from each is suggested at a time. "
            "I ignore the Werewolf / Mafia family, because it holds many different games. "
            "Families with only one game in our 3,000 aren't listed.",
            table(("Family", "Games", "Which games"), series, "plain"))

    contents = "".join(f"<li><a href='#s{i}'>{escape(title)}</a></li>" for i, (title, _) in enumerate(sections))
    PAGE.write_text(
        f"<!DOCTYPE html><html lang='en-GB'><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'><title>Phrase book</title>"
        f"<style>{STYLE}</style><h1>Phrase book</h1>"
        f"<p>Every BGG label in our {len(games):,} games and the plain-English wording paired with it. "
        f"BGG's own data isn't changed.</p><ul>{contents}</ul>"
        + "".join(content for _, content in sections)
        + "<p class='soft'>Game data from <a href='https://boardgamegeek.com'>BoardGameGeek</a>.</p></html>",
        encoding="utf-8")
    print(f"Written to {PAGE.name}: {len(book)} labels")


if __name__ == "__main__":
    main()
