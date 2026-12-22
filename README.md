# Game Monster Recommender

A free website that recommends board games by how they play.

## Where things stand

The project folder is set up. The Stage 1 data script has collected details for BGG's top 5,000 games. The matching engine works with them, and our phrase book turns BGG's labels into plain English. The website uses them too, with pop-outs that explain board game terms.

The laptop needs two free programs, both already installed: Git (saves snapshots of the project) and Python 3.13 (runs the scripts).

## What's in this folder

| Item | What it's for |
| --- | --- |
| `prototype.html` | The original one-page recommender, kept for reference |
| `assets/` | Original artwork, including the brand guide `assets/brand/BRAND.md` (private, not in git) |
| `scripts/` | Programs that run on the laptop to build the data |
| `data/raw/` | BoardGameGeek downloads (private, not in git) |
| `data/own/` | Our own game data and phrase book, separate from BGG's |
| `data/profiles/` | Our own description of how each game plays |
| `rulebooks/` | Rulebook PDFs (private, not in git) |
| `summaries/` | Rules summaries (private, not in git) |
| `docs/` | The public website |
| `tests/` | Example searches for checking the results |
| `.env` | Your secrets, such as the BGG token (private, not in git) |

## Keeping secrets safe

Tokens go in `.env` and nowhere else. Don't paste them into chat, and don't put them in `.env.example`, which is a public template.

## Refreshing the data

You need two things first: BGG's [rankings file](https://boardgamegeek.com/data_dumps/bg_ranks) in `data/raw/` (leave it zipped if it's a zip), and your BGG token after `BGG_TOKEN=` in `.env`.

Then open a terminal in this folder and run these, one at a time:

| Command | What it does |
| --- | --- |
| `python scripts/fetch_bgg.py --check` | Shows the plan without downloading anything |
| `python scripts/fetch_bgg.py --games 40` | A quick trial with 40 games |
| `python scripts/fetch_bgg.py` | The full run: 5,000 games, about 25 minutes the first time |

The result is `data/games.json`. You can stop with Ctrl+C at any time and run the command again to carry on.

**Each month:** download a new rankings file into `data/raw/` and do the full run again. Ranks and ratings come from that file. Other details are only downloaded for new games and any last fetched over 90 days ago.

To change the number of games, edit `NUMBER_OF_GAMES` near the top of `scripts/fetch_bgg.py`.

To test the script without contacting BGG, run `python -m unittest discover tests`.

## Changing the wording

`data/own/phrases.csv` is the phrase book. It opens in Excel (keep it as a CSV file when you save). Each row has BGG's label, what visitors see, what kind of trait it is, and the beginner explanation that pops out on the site. Leave the explanation blank for no pop-out. After any change, run `python scripts/build_site.py`. These are the kinds:

| Kind | Meaning | Effect on matching |
| --- | --- | --- |
| `mechanism` | How the game works | Strongest |
| `theme` | What it's about | Medium |
| `style` | What sort of game it is | Medium |
| `detail` | A small rule, such as turn order | Weakest |

Two labels with exactly the same phrase count as one trait, so only do that if they mean the same thing. Leave the phrase blank to ignore a label. Labels starting "Card Games:", "Category:" or "Mechanism:" come from BGG's families list, and only the ones in the phrase book are used. BGG's own data file is never changed. The tests check for clashes and missing labels. For a readable version with example games, run `python scripts/show_phrases.py` and open `phrase-book.html`.

## Adding our own tags

BGG has no label for some things, such as engine building. `data/own/extra_tags.csv` lists games we've tagged ourselves. In the "Use" column, `yes` switches a tag on, `no` leaves it off, and `check` means it's a suggestion waiting for a decision (also off). A new tag also needs a row in the phrase book, with the BGG label left blank. After any change, run `python scripts/build_site.py`.

## Rulebook profiles

Each file in `data/profiles/` describes how one game plays, written in our own words from its rulebook. The rulebooks stay in `rulebooks/`, named by BGG number, and never go into git. Profiles can only use traits from the phrase book or from `data/own/rulebook_traits.csv`, which lists the extra ones we've approved.

To read the profiles side by side, run `python scripts/show_profiles.py` and open `profile-review.html`.

Once a profile is marked `"approved": true`, its rulebook traits (the yellow ones on that page) count towards the recommendations. Run `python scripts/build_site.py` to pass them on to the website. Sharing a rulebook trait lifts a game, but not sharing one never counts against it, because we've only read some of the rulebooks.

## Main features

`data/own/main_features.csv` lists the two to four things that a game is really about. The "Based on" column says whether we took them from its rulebook or from general knowledge. They count double when finding matches, so a game is compared on what matters most in it. Separate them with semicolons, use only tags the game already has, and put `yes` in the "Approved" column to switch a row on. Then run `python scripts/build_site.py`.

## Checking the recommendations

| Command | What it does |
| --- | --- |
| `python scripts/try_searches.py` | Prints results for every search listed in `tests/searches.txt` |
| `python scripts/try_searches.py "Flip 7" "Sagrada"` | Tries your own search |

It uses BGG's data once `data/games.json` exists, and our own hand-tagged games until then. Add `--data own` to use our own games either way.

The settings that shape the results, such as how much theme matters, are near the top of `scripts/recommender.py`.

## Running the site on your laptop

Double-click `docs/index.html` to open it in your browser. Nothing needs to be running.

After changing the game data or the matching settings, run `python scripts/build_site.py` to package them for the site, then refresh the page.

| File | What it does |
| --- | --- |
| `docs/index.html` | The page |
| `docs/style.css` | Colours and layout |
| `docs/app.js` | Search box, filters and results |
| `docs/engine.js` | The matching engine, running in the visitor's browser |
| `docs/collection.js` | Reads a visitor's BGG collection file, in their browser |
| `docs/img/` | Logo and icons, copied unchanged from `assets/brand/`, plus the "Powered by BGG" logo BGG requires |
| `docs/site.webmanifest` | Name and icons used when someone adds the site to their phone's home screen |
| `docs/data/expansions.js` | Up to five expansions for each game. Made by the script, so don't edit it |
| `docs/data/games.js` | The packaged game data. Made by the script, so don't edit it |

The matching method exists twice: in `scripts/recommender.py` and `docs/engine.js`. To check they agree, run the build script and open `tests/engine_check.html`. It should say PASS.

## Versions of the same game

Only one version of a game is suggested at a time. We use BGG's own families, and also link games that share a main title and a designer, such as Cascadia and Cascadia: Rolling Hills. Brands that cover many different games, such as Star Wars, are listed under `BRANDS` in `scripts/recommender.py` and aren't linked this way.

## Collection import

Visitors can import the collection file they download from BGG. Their browser reads it and nothing is uploaded. The site keeps only each item's BGG number, rating, and whether it's owned, on a wishlist or an expansion.

"Recommend from my favourites" starts from one game rated 8 or more and adds the two other favourites most like it, because a few similar games give better matches than a big mixture. Each press starts from a different favourite. If fewer than three games are rated 8 or more, it uses those rated 7 or more.

After changing `docs/collection.js`, open `tests/collection_check.html`. It should say PASS. Keep your own collection file in `data/raw/`, which never goes into git.

## "Games like..." pages

`python scripts/build_pages.py` makes the full set in `docs/games-like/`, with an A to Z index page, and lists them in `docs/sitemap.xml` for search engines. It takes about a minute. Run it after `build_site.py` whenever the game data changes. Double-click `docs/games-like/index.html` to browse them.

A game only gets a page if its matches are strong and share plenty with it, or if they're reasonable and we've read its rulebook. Sharing at least four ways of playing with every match counts too, so popular games with lots of tags aren't left out. If two versions of a game would have nearly the same page, only the higher-ranked one gets it. To see a page for any other game, add its title in quotes: `python scripts/build_pages.py "Catan"`. The next full run removes it again if it doesn't qualify.

The pages are published with the rest of the site, so commit `docs/games-like/` and `docs/sitemap.xml` after each full run.

## Safety checks

Run `python -m unittest discover tests` before each upload. As well as testing the scripts, it checks that:

- the page only loads our own files, and never sends what visitors type or import
- a visitor's collection is only stored on their device, and only if they tick the box
- game names are always shown as plain text, so they can't run as code
- no private files or BGG token have been added to git

A rule near the top of `docs/index.html` (the Content-Security-Policy line) tells browsers to block anything from other websites. If we ever add something from outside, such as visitor statistics, that line has to change too.

## Publishing the site

The site is the `docs/` folder, published free by GitHub Pages at `recommender.gamemonster.co.uk`. To update it, change the files, commit and push to GitHub. The live site follows a few minutes later.

These are the settings that make it work:

| Where | Setting |
| --- | --- |
| GitHub, your profile's Settings > Pages | `gamemonster.co.uk` verified, so nobody else can use its addresses on GitHub Pages |
| GitHub, this repository's Settings > Pages | Deploy from a branch: `main`, folder `/docs`. Custom domain: `recommender.gamemonster.co.uk`. Enforce HTTPS on |
| GoDaddy DNS, TXT record | The `_github-pages-challenge-...` record from GitHub. Leave it there, or the domain stops being verified |
| GoDaddy DNS, CNAME record | `recommender` pointing to `mofmanyhobbies.github.io` |

`docs/CNAME` holds the address too, so don't delete it. If you ever take the site down or make the repository private, delete the `recommender` record in GoDaddy first.
