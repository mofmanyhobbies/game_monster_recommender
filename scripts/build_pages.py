"""Make the "Games like..." pages.

    python scripts/build_pages.py              the full set, with its index page and sitemap
    python scripts/build_pages.py "Catan"      only the games you name

The full set takes about a minute and a half. It also deletes old pages for games that no longer qualify.

Each page goes in docs/games-like/. It shows how the game plays, if we have an
approved rulebook profile, then its ten closest matches. The pages are plain
HTML with no scripts, so they work everywhere and are quick to load. The
pop-out explanations use the browser's own pop-out feature.

Search engines punish thin pages, so a game only gets a page if its matches are
strong and share plenty with it, or if they're reasonable and we've read the
rulebook. Games with a long list of traits rarely score highly, because no other
game covers all of them, so sharing plenty of ways of playing counts too. If two versions of a game would have nearly the same page, only the
higher-ranked one gets it. A page you ask for by name is made anyway, but says
"noindex" if it doesn't qualify.
"""

import argparse
import json
import re
import unicodedata
from collections import Counter
from html import escape
from itertools import groupby
from multiprocessing import Pool

from build_site import glossary
from recommender import ROOT, Recommender, best_worded, join_words, load_bgg, load_profiles

PAGES = ROOT / "docs" / "games-like"
ADDRESS = "https://recommender.gamemonster.co.uk"
SITEMAP = ROOT / "docs" / "sitemap.xml"
WORKERS = 4             # how many parts of the job to run at once
PICKS = 10
STRONG = 0.55           # average match score that earns a place in search engines
REASONABLE = 0.35       # the same, if we've read the game's rulebook
FEWEST_TRAITS = 5       # a game with fewer has too little to compare
FEWEST_SHARED = 3       # every match has to share at least this many
FAIR = 0.30             # a lower score will do if every match shares this many ways of playing:
PLENTY_SHARED = 4
SAME_PAGE = 8           # two versions sharing this many of their ten matches only need one page
TRAITS_SHOWN = 8
LONGEST_IN_TITLE = 24   # a longer trait would be cut off in search results

ABOUT_PLAY = ("mechanism", "rulebook")

FOOTER = """<footer class="wrap">
  <a class="bgg" href="https://boardgamegeek.com">
    <picture>
      <source srcset="../img/powered-by-bgg-reversed-rgb.svg" media="(prefers-color-scheme: dark)">
      <img src="../img/powered-by-bgg-rgb.svg" alt="Powered by BGG" width="342" height="76">
    </picture>
  </a>
</footer>
</body>
</html>
"""


def slugs(games):
    """{game id: file name}. If two games share a title, the lower-ranked one gets its number added."""
    names, used = {}, {"index"}
    for game in games:
        plain = unicodedata.normalize("NFKD", game["name"].replace("&", " and ")).encode("ascii", "ignore").decode()
        slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’]", "", plain.lower())).strip("-") or str(game["id"])
        if slug in used:
            slug += f"-{game['id']}"
        used.add(slug)
        names[game["id"]] = slug
    return names


def amount(low, high, unit):
    if not low and not high:
        return ""
    text = str(low or high) if not low or not high or low == high else f"{low}–{high}"
    return f"{text} {unit}{'' if text == '1' else 's'}"


def in_words(trait):
    """So that it reads well after "with": "a nature theme" but "engine building"."""
    if not trait.endswith(" theme"):
        return trait
    return f"{'an' if trait[0].lower() in 'aeiou' else 'a'} {trait}"


def compare(pick, game):
    """What's different about a pick: its complexity, time or number of players."""
    parts = []
    if pick["weight"] and game["weight"]:
        gap = pick["weight"] - game["weight"]
        parts += ["more complex"] if gap > 0.5 else ["simpler"] if gap < -0.5 else []
    if pick["playing_time"] and game["playing_time"]:
        ratio = pick["playing_time"] / game["playing_time"]
        parts += ["longer"] if ratio >= 1.4 else ["quicker"] if ratio <= 0.7 else []
    if parts:
        parts[0] = f"is {parts[0]}"
    most = pick["max_players"]
    if most and game["max_players"] and most != game["max_players"]:
        parts.append(f"plays up to {most}" if most > 1 else "is for one player only")
    if not parts:
        return f"Similar to {game['name']} in length and complexity."
    return f"Compared with {game['name']}, it {join_words(parts)}."


def also_has(engine, pick, game):
    """The two things that say most about a pick that the chosen game doesn't have. How it plays comes before themes."""
    extra = [t for t in pick["traits"] if t not in game["traits"]]
    found = []
    for kinds in (ABOUT_PLAY, ("theme",)):
        ranked = engine.ranked_traits(pick, [t for t in extra if pick["traits"][t] in kinds])
        found += best_worded(ranked, [pick])
    return found[:2]


def bgg(game, text):
    return (f'<a href="https://boardgamegeek.com/boardgame/{int(game["id"])}" target="_blank" rel="noopener" '
            f'aria-label="{escape(game["name"])} on BoardGameGeek (opens in a new tab)">{text}</a>')


def tip_id(trait):
    return "tip-" + re.sub(r"[^a-z0-9]+", "-", trait.lower()).strip("-")


def tags(traits, kind, explained, before=""):
    """A list of traits. Those we can explain are buttons that open a pop-out."""
    items = []
    for trait in traits:
        text = escape(before + trait)
        if trait in explained:
            text = f'<button type="button" class="term" popovertarget="{tip_id(trait)}">{text}</button>'
        items.append(f"<li>{text}</li>")
    return f'<ul class="{kind}">' + "".join(items) + "</ul>"


def tips(traits, explained):
    """The pop-outs themselves, one for each trait on the page."""
    return "\n".join(f'<div id="{tip_id(t)}" class="tip" popover role="dialog" aria-labelledby="{tip_id(t)}-title">'
                     f'<h2 id="{tip_id(t)}-title">{escape(t)}</h2><p>{escape(explained[t])}</p></div>'
                     for t in dict.fromkeys(traits) if t in explained)


def facts(game):
    items = [amount(game["min_players"], game["max_players"], "player"),
             f"{game['playing_time']} min" if game["playing_time"] else "",
             f"Complexity {game['weight']:.1f}/5" if game["weight"] else ""]
    return '<ul class="meta">' + "".join(f"<li>{i}</li>" for i in items if i) + "</ul>"


def year(game):
    return f" <span>({game['year']})</span>" if game["year"] else ""


def card(number, pick, game, profile, link, explained):
    other = pick["game"]
    name = f'<a href="{link}">{escape(other["name"])}</a>' if link else escape(other["name"])
    lines = [compare(other, game)]
    if pick.get("also"):
        also = [in_words(t) for t in pick["also"]]
        joined = ", plus ".join(also) if any(" and " in t for t in also) else join_words(also)
        lines[0] += f" It also has {joined}."
    if profile:
        lines.append(f"The big choice: {profile['key_decision']}")
    return (f'<article class="card"><span class="rank">#{number}</span>\n'
            f'<div class="card-top"><h3>{name}{year(other)}</h3>{facts(other)}</div>\n'
            f'{tags(pick["matched"], "matched", explained, "✓ ")}\n'
            + "".join(f"<p>{escape(line)}</p>\n" for line in lines if line)
            + f'{bgg(other, "See it on BoardGameGeek ↗")}</article>')


def strong_enough(game, picks, profile):
    """Is there enough here for a page worth finding in a search engine?"""
    if len(picks) < PICKS:
        return False
    average = sum(p["score"] for p in picks) / PICKS
    if profile and average >= REASONABLE:
        return True
    about_play = {t for t, kind in game["traits"].items() if kind in ABOUT_PLAY}
    if average >= FAIR and all(len(about_play & p["game"]["traits"].keys()) >= PLENTY_SHARED for p in picks):
        return True
    return (average >= STRONG and len(game["traits"]) >= FEWEST_TRAITS and len(about_play) >= 2
            and all(len(game["traits"].keys() & p["game"]["traits"].keys()) >= FEWEST_SHARED for p in picks))



def choose(games, answers, profiles):
    """The games that get a page. games go from highest to lowest ranked."""
    chosen, by_series = [], {}
    for game in games:
        picks = answers[game["id"]]["picks"]
        if not strong_enough(game, picks, profiles.get(game["id"])):
            continue
        matches = {p["game"]["id"] for p in picks}
        versions = [other for name in game["series"] for other in by_series.get(name, [])]
        if game["id"] not in profiles and any(len(matches & other) >= SAME_PAGE for other in versions):
            continue
        chosen.append(game)
        for name in game["series"]:
            by_series.setdefault(name, []).append(matches)
    return chosen


def page_top(heading, about, address, crumbs, h1, lead, listed=True):
    """Everything above the main part of a page. heading, about, h1 and lead must already be escaped."""
    trail = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": name, "item": link} for i, (name, link) in enumerate(crumbs, 1)]}
    trail = json.dumps(trail, ensure_ascii=False).replace("<", "\\u003c")
    robots = "" if listed else '<meta name="robots" content="noindex">\n'
    return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{heading}</title>
<meta name="description" content="{about}">
{robots}<meta name="theme-color" content="#0b3f45">
<link rel="canonical" href="{address}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Game Monster">
<meta property="og:url" content="{address}">
<meta property="og:title" content="{heading}">
<meta property="og:description" content="{about}">
<meta property="og:image" content="{ADDRESS}/img/logo_social.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="../img/icon_32.png" sizes="32x32" type="image/png">
<link rel="icon" href="../img/icon.svg" sizes="any" type="image/svg+xml">
<link rel="apple-touch-icon" href="../img/icon_180.png">
<link rel="stylesheet" href="../style.css">
<script type="application/ld+json">{trail}</script>
</head>
<body class="like">

<header>
  <div class="wrap">
    <a class="home" href="../index.html"><img class="logo" src="../img/logo.svg" alt="Game Monster Recommender" width="216" height="112"></a>
    <h1>{h1}</h1>
    <p>{lead}</p>
  </div>
</header>

"""


def make_page(game, answer, profiles, names, linked, worth, explained):
    """Returns (the page's HTML, whether search engines may list it).

    worth says how much each of the game's traits tells you about it, and
    explained holds the pop-out text for each trait: {trait: explanation}.
    """
    picks = answer["picks"]
    profile = profiles.get(game["id"])
    listed = strong_enough(game, picks, profile)
    title = escape(game["name"])
    address = f"{ADDRESS}/games-like/{names[game['id']]}"

    # What the matches share most, favouring the traits that say most about this game.
    shared = Counter(t for p in picks for t in game["traits"] if t in p["game"]["traits"])
    top = sorted(shared, key=lambda t: (-shared[t] * worth[t], t))
    top = [t for t in top if shared[t] >= 3 and len(t) <= LONGEST_IN_TITLE and game["traits"][t] not in ("detail", "style")] or top
    # A second game with the same name needs its year in the title to tell them apart.
    repeat = f" ({game['year']})" if names[game["id"]].endswith(f"-{game['id']}") else ""
    heading = f"Games like {title}{repeat}: {len(picks)} picks" + (f" with {escape(in_words(top[0]))}" if top else "")
    first = [p["game"]["name"] for p in picks[:3]]
    about = f"If you love {game['name']}, try {join_words(first).replace(' and ', ' or ') if not any(' and ' in n for n in first) else ', '.join(first)}."
    about += f" {len(picks)} board games that play in a similar way, with what each one shares and how it compares."
    lead = f"These {len(picks)} board games play the most like {game['name']}."
    if top and shared[top[0]] >= 3:
        both = [f"{t} ({'all' if shared[t] == len(picks) else shared[t]} of them)" for t in top[:2]]
        lead += f" The biggest {'things' if len(both) > 1 else 'thing'} they share {'are' if len(both) > 1 else 'is'} {join_words(both)}."

    plays = [f"<h2>How {title} plays</h2>", facts(game)]
    if profile:
        plays += [f"<p>{escape(profile['turn'])}</p>",
                  f"<p><strong>The big choice:</strong> {escape(profile['key_decision'])}</p>",
                  f"<p><strong>What makes it exciting:</strong> {escape(profile['tension'])}</p>"]
    plays += [tags(answer["common_ground"][:TRAITS_SHOWN], "traits", explained), f'<p>{bgg(game, f"{title} on BoardGameGeek ↗")}</p>']
    cards = "\n".join(card(i, p, game, profiles.get(p["game"]["id"]),
                           f"{names[p['game']['id']]}.html" if p["game"]["id"] in linked else "", explained)
                      for i, p in enumerate(picks, 1))

    on_page = answer["common_ground"][:TRAITS_SHOWN] + [t for p in picks for t in p["matched"]]
    if any(t in explained for t in on_page):
        plays.insert(-1, '<p class="tip-hint">New to board games? Press any underlined phrase to see what it means.</p>')

    page = page_top(heading, escape(about), address,
                    [("Game Monster Recommender", f"{ADDRESS}/"), ("Games like...", f"{ADDRESS}/games-like/"),
                     (f"Games like {game['name']}", address)],
                    f"Games like {title}", escape(lead), listed)
    newline = "\n"
    return f"""{page}<main class="wrap">
<section id="common">
{newline.join(plays)}
</section>
<h2 class="picks">{len(picks)} games to try</h2>
<div class="results">
{cards}
</div>
<section class="more">
  <h2>Love more than one game?</h2>
  <p>Add another favourite and we'll look for games that blend it with {title}. It's free, with no account needed.</p>
  <p class="jump"><a href="../index.html#game={int(game['id'])}">Mix {title} with another game</a></p>
  <p class="all"><a href="index.html">See all our "Games like" pages</a></p>
</section>
</main>

{tips(on_page, explained)}

{FOOTER}""", listed


def sort_name(game):
    """For A to Z order: "The Crew" goes under C, and accents are ignored."""
    plain = unicodedata.normalize("NFKD", game["name"]).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"[^a-z0-9 ]+", "", plain).strip()
    return re.sub(r"^(the|an|a) (?=.)", "", plain) or game["name"]


def letter(game):
    first = sort_name(game)[0].upper()
    return first if "A" <= first <= "Z" else "0–9"


def make_index(games, names):
    """The page that lists every "Games like..." page, from A to Z."""
    sections = []
    for name, group in groupby(sorted(games, key=lambda g: (letter(g) != "0–9", sort_name(g), g["id"])), key=letter):
        group = list(group)
        links = "\n".join(f'<li><a href="{names[g["id"]]}.html">{escape(g["name"])}</a>{year(g)}</li>' for g in group)
        count = f"{len(group)} game{'' if len(group) == 1 else 's'}"
        sections.append(f'<details><summary>{name} <span>({count})</span></summary>\n<ul class="links">\n{links}\n</ul></details>')
    about = f"Pick a board game you love and see ten more that play in a similar way. {len(games):,} games, from A to Z."
    top = page_top("Games like...: board games that play like your favourites", about, f"{ADDRESS}/games-like/",
                   [("Game Monster Recommender", f"{ADDRESS}/"), ("Games like...", f"{ADDRESS}/games-like/")],
                   "Games like...", "Pick a game you love and see ten more that play in a similar way.")
    newline = "\n"
    return f"""{top}<main class="wrap">
<h2 class="picks">Choose a letter</h2>
<div class="letters">
{newline.join(sections)}
</div>
<section class="more">
  <h2>Can't find your game?</h2>
  <p>These pages only cover games with plenty of close matches. The recommender covers thousands more.</p>
  <p class="jump"><a href="../index.html">Search all our games</a></p>
</section>
</main>

{FOOTER}"""


def make_sitemap(addresses):
    """The list of pages we'd like search engines to read."""
    links = "\n".join(f"<url><loc>{escape(a)}</loc></url>" for a in addresses)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{links}\n</urlset>\n'


def find_matches(part):
    """One worker's share of the games. Sends back ids, not whole games, to save memory."""
    games = load_bgg()
    engine = Recommender(games)
    found = {}
    for game in games[part::WORKERS]:
        answer = engine.recommend([game], count=PICKS)
        answer["picks"] = [{**p, "game": p["game"]["id"]} for p in answer["picks"]]
        found[game["id"]] = answer
    return found


def all_matches(games):
    by_id = {g["id"]: g for g in games}
    with Pool(WORKERS) as pool:
        found = {k: v for part in pool.map(find_matches, range(WORKERS)) for k, v in part.items()}
    for answer in found.values():
        for pick in answer["picks"]:
            pick["game"] = by_id[pick["game"]]
    return found


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description='Make the "Games like..." pages.')
    parser.add_argument("games", nargs="*", help="only make pages for these games")
    titles = parser.parse_args().games
    games = load_bgg()
    engine = Recommender(games)
    names = slugs(games)
    profiles = {p["id"]: p for p in load_profiles() if p["approved"]}
    PAGES.mkdir(parents=True, exist_ok=True)
    if titles:
        found = [(title, engine.find(title)) for title in titles]
        for title, game in found:
            if not game:
                print(f"We don't have {title}.")
        wanted = [game for _, game in found if game]
        answers = {g["id"]: engine.recommend([g], count=PICKS) for g in wanted}
        linked = {g["id"] for g in games if (PAGES / f"{names[g['id']]}.html").exists()} | set(answers)
    else:
        print("Finding the matches for every game...")
        answers = all_matches(games)
        wanted = choose(games, answers, profiles)
        linked = {g["id"] for g in wanted}

    every_trait = {trait for game in games for trait in game["traits"]}
    explained = {trait: entry[0] for trait, entry in glossary(every_trait, "bgg").items() if entry[0]}
    for game in wanted:
        worth = {trait: engine.value(game, trait) for trait in game["traits"]}
        for pick in answers[game["id"]]["picks"]:
            pick["also"] = also_has(engine, pick["game"], game)
        page, listed = make_page(game, answers[game["id"]], profiles, names, linked, worth, explained)
        write(PAGES / f"{names[game['id']]}.html", page)
        if titles:
            print(f"{names[game['id']]}.html: {'can be listed in' if listed else 'hidden from'} search engines")
    if titles:
        return

    write(PAGES / "index.html", make_index(wanted, names))
    write(SITEMAP, make_sitemap([f"{ADDRESS}/", f"{ADDRESS}/games-like/"]
                                + [f"{ADDRESS}/games-like/{names[g['id']]}" for g in wanted]))
    current = {f"{names[g['id']]}.html" for g in wanted} | {"index.html"}
    old = [path for path in PAGES.glob("*.html") if path.name not in current]
    for path in old:
        path.unlink()
    print(f"Made {len(wanted):,} pages, plus the index page and sitemap. Removed {len(old)} old pages.")


if __name__ == "__main__":
    main()
