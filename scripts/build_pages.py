"""Make the "Games like..." pages.

    python scripts/build_pages.py              the five sample pages
    python scripts/build_pages.py "Catan"      pages for the games you name

Each page goes in docs/games-like/. It shows how the game plays, if we have an
approved rulebook profile, then its ten closest matches. The pages are plain
HTML with no scripts, so they work everywhere and are quick to load. The
pop-out explanations use the browser's own pop-out feature.

Search engines punish thin pages, so a page only asks to be listed if its
matches are strong, or if they're reasonable and we've read the rulebook. The rest say "noindex".
"""

import argparse
import json
import re
import unicodedata
from collections import Counter
from html import escape

from build_site import glossary
from recommender import ROOT, Recommender, join_words, load_bgg, load_profiles

PAGES = ROOT / "docs" / "games-like"
ADDRESS = "https://recommender.gamemonster.co.uk"
SAMPLES = ("Wingspan", "Flip 7", "Codenames", "Azul", "Catan")
PICKS = 10
STRONG = 0.55           # average match score that earns a place in search engines
REASONABLE = 0.35       # the same, if we've read the game's rulebook
TRAITS_SHOWN = 8
LONGEST_IN_TITLE = 24   # a longer trait would be cut off in search results


def slugs(games):
    """{game id: file name}. If two games share a title, the lower-ranked one gets its number added."""
    names, used = {}, set()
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
    if profile:
        lines.append(f"The big choice: {profile['key_decision']}")
    return (f'<article class="card"><span class="rank">#{number}</span>\n'
            f'<div class="card-top"><h3>{name}{year(other)}</h3>{facts(other)}</div>\n'
            f'{tags(pick["matched"], "matched", explained, "✓ ")}\n'
            + "".join(f"<p>{escape(line)}</p>\n" for line in lines if line)
            + f'{bgg(other, "See it on BoardGameGeek ↗")}</article>')


def make_page(game, answer, profiles, names, linked, worth, explained):
    """Returns (the page's HTML, whether search engines may list it).

    worth says how much each of the game's traits tells you about it, and
    explained holds the pop-out text for each trait: {trait: explanation}.
    """
    picks = answer["picks"]
    profile = profiles.get(game["id"])
    listed = len(picks) == PICKS and sum(p["score"] for p in picks) / PICKS >= (REASONABLE if profile else STRONG)
    title = escape(game["name"])
    address = f"{ADDRESS}/games-like/{names[game['id']]}"

    # What the matches share most, favouring the traits that say most about this game.
    shared = Counter(t for p in picks for t in game["traits"] if t in p["game"]["traits"])
    top = sorted(shared, key=lambda t: (-shared[t] * worth[t], t))
    top = [t for t in top if shared[t] >= 3 and len(t) <= LONGEST_IN_TITLE and game["traits"][t] not in ("detail", "style")] or top
    heading = f"Games like {title}: {len(picks)} picks" + (f" with {escape(in_words(top[0]))}" if top else "")
    first = [p["game"]["name"] for p in picks[:3]]
    about = f"If you love {game['name']}, try {join_words(first).replace(' and ', ' or ') if not any(' and ' in n for n in first) else ', '.join(first)}."
    about += f" {len(picks)} board games that play in a similar way, with what each one shares and how it compares."
    lead = f"These {len(picks)} board games play the most like {game['name']}."
    if top and shared[top[0]] >= 3:
        both = [f"{t} ({'all' if shared[t] == len(picks) else shared[t]} of them)" for t in top[:2]]
        lead += f" The biggest {'things' if len(both) > 1 else 'thing'} they share {'are' if len(both) > 1 else 'is'} {join_words(both)}."

    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Game Monster Recommender", "item": f"{ADDRESS}/"},
        {"@type": "ListItem", "position": 2, "name": f"Games like {game['name']}", "item": address}]}
    crumbs = json.dumps(crumbs, ensure_ascii=False).replace("<", "\\u003c")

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

    newline = "\n"
    return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{heading}</title>
<meta name="description" content="{escape(about)}">
{'' if listed else '<meta name="robots" content="noindex">' + newline}<meta name="theme-color" content="#0b3f45">
<link rel="canonical" href="{address}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Game Monster">
<meta property="og:url" content="{address}">
<meta property="og:title" content="{heading}">
<meta property="og:description" content="{escape(about)}">
<meta property="og:image" content="{ADDRESS}/img/logo_social.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="../img/icon_32.png" sizes="32x32" type="image/png">
<link rel="icon" href="../img/icon.svg" sizes="any" type="image/svg+xml">
<link rel="apple-touch-icon" href="../img/icon_180.png">
<link rel="stylesheet" href="../style.css">
<script type="application/ld+json">{crumbs}</script>
</head>
<body class="like">

<header>
  <div class="wrap">
    <a class="home" href="../index.html"><img class="logo" src="../img/logo.svg" alt="Game Monster Recommender" width="216" height="112"></a>
    <h1>Games like {title}</h1>
    <p>{escape(lead)}</p>
  </div>
</header>

<main class="wrap">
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
</section>
</main>

{tips(on_page, explained)}

<footer class="wrap">
  <a class="bgg" href="https://boardgamegeek.com">
    <picture>
      <source srcset="../img/powered-by-bgg-reversed-rgb.svg" media="(prefers-color-scheme: dark)">
      <img src="../img/powered-by-bgg-rgb.svg" alt="Powered by BGG" width="342" height="76">
    </picture>
  </a>
</footer>
</body>
</html>
""", listed


def main():
    parser = argparse.ArgumentParser(description='Make the "Games like..." pages.')
    parser.add_argument("games", nargs="*", default=SAMPLES)
    games = load_bgg()
    engine = Recommender(games)
    names = slugs(games)
    profiles = {p["id"]: p for p in load_profiles() if p["approved"]}
    wanted = []
    for title in parser.parse_args().games:
        game = engine.find(title)
        if game:
            wanted.append(game)
        else:
            print(f"We don't have {title}.")
    linked = {g["id"] for g in wanted}
    every_trait = {trait for game in games for trait in game["traits"]}
    explained = {trait: entry[0] for trait, entry in glossary(every_trait, "bgg").items() if entry[0]}
    PAGES.mkdir(parents=True, exist_ok=True)
    for game in wanted:
        worth = {trait: engine.value(game, trait) for trait in game["traits"]}
        page, listed = make_page(game, engine.recommend([game], count=PICKS), profiles, names, linked, worth, explained)
        path = PAGES / f"{names[game['id']]}.html"
        path.write_text(page, encoding="utf-8", newline="\n")
        print(f"{path.relative_to(ROOT)}: {'can be listed in' if listed else 'hidden from'} search engines")


if __name__ == "__main__":
    main()
