"""Collect board game details from BoardGameGeek (BGG) into data/games.json.

How to run it, from the project folder:

    python scripts/fetch_bgg.py --check      show the plan, download nothing
    python scripts/fetch_bgg.py --games 40   a quick trial with 40 games
    python scripts/fetch_bgg.py              the full run

It needs two things first:
  * BGG's rankings file (.zip or .csv) in data/raw/
  * your BGG token in the .env file

Every game's details are saved in data/raw/things/ as they arrive, so you can
stop at any time (Ctrl+C) and run it again to carry on where it left off.
"""

import argparse
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# ---------- Settings you might want to change ----------
NUMBER_OF_GAMES = 5000      # how many top-ranked games to include
SECONDS_BETWEEN_CALLS = 5   # pause between requests, to be polite to BGG
REFRESH_AFTER_DAYS = 90     # download a game's details again once this old
# -------------------------------------------------------

GAMES_PER_REQUEST = 20      # BGG's documented maximum
ATTEMPTS_PER_REQUEST = 6
LONGEST_WAIT = 300          # seconds
FAILURES_BEFORE_STOPPING = 3

API_URL = "https://boardgamegeek.com/xmlapi2/thing"
ROOT = Path(__file__).resolve().parent.parent


class StopRun(Exception):
    """A problem that means the run can't continue, explained in plain English."""


class RequestFailed(Exception):
    """One request failed even after several attempts."""


# ---------- Reading the local files ----------

def read_token(env_path):
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "BGG_TOKEN":
                return value.strip().strip("\"'")
    return ""


def find_ranks_file(raw_dir):
    found = [p for p in raw_dir.glob("*rank*") if p.suffix.lower() in (".csv", ".zip")]
    if not found:
        raise StopRun(
            "I can't find BGG's rankings file in data/raw/.\n"
            "Download it from https://boardgamegeek.com/data_dumps/bg_ranks "
            "(log in first) and put it in that folder."
        )
    return max(found, key=lambda p: p.stat().st_mtime)


def read_ranks_text(path):
    if path.suffix.lower() == ".csv":
        return path.read_text(encoding="utf-8-sig")
    try:
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise StopRun(f"I expected one CSV file inside {path.name}, but found {len(names)}.")
            return archive.read(names[0]).decode("utf-8-sig")
    except zipfile.BadZipFile:
        raise StopRun(f"{path.name} is damaged or incomplete. Please download it again.")


def top_ranked_games(path, how_many):
    """The best-ranked base games, as rows from the rankings file."""
    reader = csv.DictReader(io.StringIO(read_ranks_text(path), newline=""))
    columns = reader.fieldnames or []
    needed = {"id", "name", "rank", "average", "bayesaverage", "is_expansion"}
    missing = needed - set(columns)
    if missing:
        raise StopRun(
            f"{path.name} doesn't have the columns I expected.\n"
            f"Missing: {', '.join(sorted(missing))}\nFound: {', '.join(columns)}"
        )
    ranked = [
        row for row in reader
        if (whole_number(row["rank"]) or 0) > 0
        and whole_number(row["id"])
        and row["is_expansion"].strip() in ("", "0")
    ]
    ranked.sort(key=lambda row: int(row["rank"]))
    return ranked[:how_many]


def read_expansions(path):
    """Every expansion in the rankings file, by its BGG id."""
    reader = csv.DictReader(io.StringIO(read_ranks_text(path), newline=""))
    return {row["id"]: {"id": int(row["id"]), "name": row["name"],
                        "year": whole_number(row.get("yearpublished")) or None,
                        "ratings": whole_number(row.get("usersrated")) or 0}
            for row in reader if row["is_expansion"].strip() == "1"}


# ---------- Talking to BGG ----------

class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect, so the token can't be passed to another site."""

    def redirect_request(self, *args, **kwargs):
        return None


def wait_time(attempt, retry_after):
    """Wait longer after each failure, or as long as BGG asks if that's more."""
    wait = 10 * 2 ** attempt
    if retry_after and retry_after.strip().isdigit():
        wait = max(wait, int(retry_after))
    return min(wait, LONGEST_WAIT)


def request_games(ids, token, api_url=API_URL, sleep=time.sleep):
    """Ask BGG for up to 20 games. Returns {id: XML element}."""
    request = urllib.request.Request(
        f"{api_url}?id={','.join(map(str, ids))}&stats=1",
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "python-board-game-data-script/1.0",
        },
    )
    opener = urllib.request.build_opener(NoRedirects)
    problem = ""
    for attempt in range(ATTEMPTS_PER_REQUEST):
        retry_after = None
        try:
            with opener.open(request, timeout=60) as response:
                if response.status == 200:
                    root = ET.fromstring(response.read())
                    if root.tag == "items":
                        return {int(item.get("id")): item for item in root.findall("item")}
                    problem = "BGG sent an unexpected reply"
                else:  # 202 means "queued, ask again shortly"
                    problem = f"BGG isn't ready yet (code {response.status})"
                    retry_after = response.headers.get("Retry-After")
        except urllib.error.HTTPError as error:
            retry_after = error.headers.get("Retry-After")
            error.close()
            if error.code in (401, 403):
                raise StopRun(
                    f"BGG refused the request (code {error.code}). Check that the token in "
                    ".env is complete and that BGG has approved your application."
                )
            if error.code != 429 and error.code < 500:
                raise StopRun(f"BGG rejected the request (code {error.code}), so I've stopped.")
            problem = f"BGG is busy or having trouble (code {error.code})"
        except ET.ParseError:
            problem = "BGG sent a reply I couldn't read"
        except OSError as error:  # no connection, timed out, and so on
            problem = f"connection problem ({error})"

        if attempt < ATTEMPTS_PER_REQUEST - 1:
            wait = wait_time(attempt, retry_after)
            print(f"  {problem}. Trying again in {wait} seconds.", flush=True)
            sleep(wait)
    raise RequestFailed(problem)


# ---------- Saving files safely ----------

def save_file(path, data):
    """Write to a temporary file first, so a crash can't leave a half-written one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def load_saved_game(path):
    try:
        return ET.fromstring(path.read_bytes())
    except (OSError, ET.ParseError):
        return None


def needs_download(path, refresh_after_days):
    if load_saved_game(path) is None:
        return True
    return time.time() - path.stat().st_mtime > refresh_after_days * 86400


def download_missing(ids, things_dir, token, api_url, delay, sleep):
    """Fetch and save games. Returns {id: reason} for any that failed."""
    failed = {}
    failures_in_a_row = 0
    batches = [ids[i:i + GAMES_PER_REQUEST] for i in range(0, len(ids), GAMES_PER_REQUEST)]
    for number, batch in enumerate(batches, start=1):
        if number > 1:
            sleep(delay)
        try:
            items = request_games(batch, token, api_url, sleep)
        except RequestFailed as error:
            failures_in_a_row += 1
            failed.update({game_id: str(error) for game_id in batch})
            if failures_in_a_row >= FAILURES_BEFORE_STOPPING:
                raise StopRun(
                    f"{failures_in_a_row} requests in a row failed ({error}), so I've stopped.\n"
                    "Everything downloaded so far is saved. Try again later to carry on."
                )
            continue
        failures_in_a_row = 0
        for game_id in batch:
            if game_id in items:
                save_file(things_dir / f"{game_id}.xml", ET.tostring(items[game_id], encoding="utf-8"))
            else:
                failed[game_id] = "BGG didn't return this game"
        print(f"  Request {number} of {len(batches)} done", flush=True)
    return failed


# ---------- Turning BGG's reply into one tidy record ----------

def whole_number(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def decimal(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def value_of(item, tag):
    element = item.find(tag)
    return None if element is None else element.get("value")


def best_player_counts(item):
    """The player count(s) with the most 'Best' votes in BGG's poll.

    Kept as text because BGG uses values such as "4+" for "more than 4".
    """
    votes = {}
    for results in item.findall("poll[@name='suggested_numplayers']/results"):
        for result in results.findall("result"):
            if result.get("value") == "Best":
                votes[results.get("numplayers")] = whole_number(result.get("numvotes")) or 0
    most = max(votes.values(), default=0)
    return [count for count, total in votes.items() if total == most] if most else []


PLAY_GROUPS = ("Card Games: ", "Category: ", "Mechanism: ")


def make_record(item, row, expansions):
    """BGG's values as they are. BGG uses 0 for 'unknown', which becomes null."""
    names = [n.get("value") for n in item.findall("name") if n.get("type") == "primary"]

    def links(kind):
        return [link.get("value") for link in item.findall("link") if link.get("type") == kind]

    add_ons = [expansions[link.get("id")] for link in item.findall("link")
               if link.get("type") == "boardgameexpansion" and link.get("id") in expansions]
    return {
        "id": int(item.get("id")),
        "name": names[0] if names else row["name"],
        "year": whole_number(value_of(item, "yearpublished")) or None,
        "min_players": whole_number(value_of(item, "minplayers")) or None,
        "max_players": whole_number(value_of(item, "maxplayers")) or None,
        "best_players": best_player_counts(item),
        "playing_time": whole_number(value_of(item, "playingtime")) or None,
        "weight": decimal(value_of(item, "statistics/ratings/averageweight")) or None,
        "rank": int(row["rank"]),
        "rating": decimal(row["average"]) or None,
        "bayes_rating": decimal(row["bayesaverage"]) or None,
        "mechanics": links("boardgamemechanic"),
        "categories": links("boardgamecategory"),
        "designers": links("boardgamedesigner"),
        # Such as "Game: Codenames", which links all the versions of a game.
        "families": [name for name in links("boardgamefamily") if name.startswith("Game: ")],
        # Such as "Mechanism: Roll-and-Write": groups that say how a game plays.
        "groups": [name for name in links("boardgamefamily") if name.startswith(PLAY_GROUPS)],
        "expansions": sorted(add_ons, key=lambda e: (-e["ratings"], e["name"])),  # best known first
    }


def print_report(games, failed, names, out_of_date, skipped, wanted):
    print(f"\nFinished: {len(games)} of {wanted} games are in games.json.")
    if skipped:
        print(f"Left out because BGG lists them as expansions: {skipped}")
    if out_of_date:
        print(f"Couldn't be refreshed, so older saved details were used: {out_of_date}")
    print(f"Failed: {len(failed)}")
    for game_id, reason in list(failed.items())[:20]:
        print(f"  {names[game_id]} ({game_id}): {reason}")
    if len(failed) > 20:
        print(f"  ...and {len(failed) - 20} more")
    gaps = {field: sum(g[field] in (None, []) for g in games) for field in (games[0] if games else {})
            if field not in ("families", "groups", "expansions")}  # many games have none
    gaps = {field: count for field, count in gaps.items() if count}
    print("Games with missing details:" if gaps else "No missing details.")
    for field, count in gaps.items():
        print(f"  {field}: {count}")


# ---------- The whole run ----------

def run(root=ROOT, how_many=NUMBER_OF_GAMES, check_only=False, api_url=API_URL,
        delay=SECONDS_BETWEEN_CALLS, refresh_after_days=REFRESH_AFTER_DAYS, sleep=time.sleep):
    raw_dir = root / "data" / "raw"
    things_dir = raw_dir / "things"

    ranks_file = find_ranks_file(raw_dir)
    rows = top_ranked_games(ranks_file, how_many)
    if not rows:
        raise StopRun(f"I couldn't find any ranked games in {ranks_file.name}.")
    expansions = read_expansions(ranks_file)
    names = {int(row["id"]): row["name"] for row in rows}
    to_fetch = [i for i in names if needs_download(things_dir / f"{i}.xml", refresh_after_days)]
    requests = -(-len(to_fetch) // GAMES_PER_REQUEST)

    print(f"Rankings file: {ranks_file.name}")
    print(f"Games wanted: {len(rows)}. Already saved: {len(rows) - len(to_fetch)}. "
          f"To download: {len(to_fetch)}, in {requests} requests.")
    token = read_token(root / ".env")
    if check_only:
        print(f"BGG token in .env: {'yes' if token else 'not yet'}")
        print("This was only a check. Nothing was downloaded.")
        return None

    failed = {}
    if to_fetch:
        if not token:
            raise StopRun("There's no BGG token yet. Paste it after BGG_TOKEN= in the .env file.")
        print(f"This should take at least {max(1, round(requests * delay / 60))} minute(s).", flush=True)
        failed = download_missing(to_fetch, things_dir, token, api_url, delay, sleep)

    games, skipped, out_of_date = [], 0, 0
    for row in rows:
        game_id = int(row["id"])
        item = load_saved_game(things_dir / f"{game_id}.xml")
        if item is None:
            failed.setdefault(game_id, "saved details couldn't be read")
            continue
        if failed.pop(game_id, None):
            out_of_date += 1
        if item.get("type") == "boardgameexpansion":
            skipped += 1
            continue
        games.append(make_record(item, row, expansions))
    if not games:
        raise StopRun("No games could be collected, so games.json was left as it was.")

    output = {
        "source": "BoardGameGeek (https://boardgamegeek.com)",
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ranks_file": ranks_file.name,
        "games": games,
    }
    text = json.dumps(output, ensure_ascii=False, indent=1)
    save_file(root / "data" / "games.json", text.encode("utf-8"))
    print_report(games, failed, names, out_of_date, skipped, len(rows))
    return output


def positive_number(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main():
    sys.stdout.reconfigure(errors="replace")  # some game names can't be shown on Windows
    parser = argparse.ArgumentParser(description="Collect game details from BoardGameGeek.")
    parser.add_argument("--games", type=positive_number, default=NUMBER_OF_GAMES,
                        help=f"how many top-ranked games to include (normally {NUMBER_OF_GAMES})")
    parser.add_argument("--check", action="store_true", help="show the plan without downloading")
    options = parser.parse_args()
    try:
        run(how_many=options.games, check_only=options.check)
    except StopRun as problem:
        print(f"\nStopped: {problem}")
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Everything downloaded so far is saved. Run it again to carry on.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
