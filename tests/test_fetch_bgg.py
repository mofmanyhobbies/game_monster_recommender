"""Tests for scripts/fetch_bgg.py, using invented games and a pretend BGG.

Nothing here contacts the real BGG. Run from the project folder with:

    python -m unittest discover tests
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch_bgg  # noqa: E402

HEADER = "id,name,yearpublished,rank,bayesaverage,average,usersrated,is_expansion\n"


def game_xml(game_id):
    return f"""<item type="boardgame" id="{game_id}">
      <name type="alternate" value="Other name"/>
      <name type="primary" value="Gäme &amp; {game_id} 遊"/>
      <yearpublished value="2020"/><minplayers value="2"/><maxplayers value="4"/>
      <playingtime value="0"/>
      <poll name="suggested_numplayers">
        <results numplayers="2"><result value="Best" numvotes="3"/></results>
        <results numplayers="3"><result value="Best" numvotes="9"/>
          <result value="Recommended" numvotes="50"/></results>
        <results numplayers="4+"><result value="Best" numvotes="0"/></results>
      </poll>
      <link type="boardgamemechanic" id="1" value="Push Your Luck"/>
      <link type="boardgamecategory" id="2" value="Dice"/>
      <link type="boardgamedesigner" id="3" value="A. Designer"/>
      <link type="boardgamefamily" id="4" value="Game: Example"/>
      <link type="boardgamefamily" id="5" value="Theme: Cats"/>
      <link type="boardgamefamily" id="6" value="Card Games: Climbing"/>
      <link type="boardgameexpansion" id="900" value="Small"/>
      <link type="boardgameexpansion" id="901" value="Big"/>
      <link type="boardgameexpansion" id="999" value="Not in the rankings file"/>
      <statistics><ratings><averageweight value="2.5"/></ratings></statistics>
    </item>"""


class PretendBGG(BaseHTTPRequestHandler):
    def do_GET(self):
        ids = [int(i) for i in parse_qs(urlparse(self.path).query)["id"][0].split(",")]
        self.server.calls.append((ids, self.headers.get("Authorization")))
        code = self.server.codes.pop(0) if self.server.codes else self.server.default_code
        games = "".join(game_xml(i) for i in ids if i not in self.server.unknown)
        body = f"<items>{games}</items>".encode() if code == 200 else b"<html>"
        self.send_response(code)
        if code == 302:
            self.send_header("Location", self.path)
        if code == 429:
            self.send_header("Retry-After", "77")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FetchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.raw = self.root / "data" / "raw"
        self.raw.mkdir(parents=True)
        (self.root / ".env").write_text("# note\nBGG_TOKEN=test-token\n")

        self.bgg = HTTPServer(("127.0.0.1", 0), PretendBGG)
        self.bgg.calls, self.bgg.codes, self.bgg.unknown = [], [], set()
        self.bgg.default_code = 200
        threading.Thread(target=self.bgg.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.bgg.server_close)
        self.addCleanup(self.bgg.shutdown)
        self.waits = []

    def write_ranks(self, count, extra=""):
        # Listed worst first, to prove the script sorts by rank.
        rows = "".join(f'{i},"Game, {i}",2020,{i},7.5,8.1,100,0\n' for i in range(count, 0, -1))
        (self.raw / "boardgames_ranks.csv").write_text(HEADER + rows + extra, encoding="utf-8")

    def run_script(self, **options):
        self.report = io.StringIO()
        with contextlib.redirect_stdout(self.report):
            return fetch_bgg.run(root=self.root, sleep=self.waits.append,
                                 api_url=f"http://127.0.0.1:{self.bgg.server_port}/thing", **options)

    def saved(self):
        return json.loads((self.root / "data" / "games.json").read_text(encoding="utf-8"))

    def test_full_run_in_batches_with_pauses_and_token(self):
        self.write_ranks(45)
        self.run_script()
        self.assertEqual([len(ids) for ids, _ in self.bgg.calls], [20, 20, 5])
        self.assertEqual({token for _, token in self.bgg.calls}, {"Bearer test-token"})
        self.assertEqual(self.waits, [5, 5])
        self.assertEqual([g["rank"] for g in self.saved()["games"]], list(range(1, 46)))

    def test_record_contents(self):
        self.write_ranks(1, "900,Small,2021,0,0,8,100,1\n901,Big,0,0,0,8,500,1\n")
        self.run_script()
        self.assertEqual(self.saved()["games"][0], {
            "id": 1, "name": "Gäme & 1 遊", "year": 2020, "min_players": 2, "max_players": 4,
            "best_players": ["3"], "playing_time": None, "weight": 2.5, "rank": 1,
            "rating": 8.1, "bayes_rating": 7.5, "mechanics": ["Push Your Luck"],
            "categories": ["Dice"], "designers": ["A. Designer"],
            "families": ["Game: Example"],
            "groups": ["Card Games: Climbing"],
            "expansions": [{"id": 901, "name": "Big", "year": None, "ratings": 500},
                           {"id": 900, "name": "Small", "year": 2021, "ratings": 100}],
        })
        self.assertIn("playing_time: 1", self.report.getvalue())

    def test_skips_expansions_and_unranked_games(self):
        self.write_ranks(2, "900,Expansion,2020,1,7,8,100,1\n901,Unranked,2020,0,0,8,1,0\n")
        self.run_script()
        self.assertEqual([g["id"] for g in self.saved()["games"]], [1, 2])

    def test_number_of_games_setting(self):
        self.write_ranks(10)
        self.run_script(how_many=3)
        self.assertEqual([g["id"] for g in self.saved()["games"]], [1, 2, 3])

    def test_second_run_only_downloads_new_and_old_games(self):
        self.write_ranks(5)
        self.run_script()
        self.bgg.calls.clear()
        self.run_script()
        self.assertEqual(self.bgg.calls, [])
        os.utime(self.raw / "things" / "2.xml", (0, 0))
        (self.raw / "things" / "4.xml").write_text("<item id=")  # damaged
        self.write_ranks(6)
        self.run_script()
        self.assertEqual([ids for ids, _ in self.bgg.calls], [[2, 4, 6]])
        self.assertEqual(len(self.saved()["games"]), 6)

    def test_retries_when_bgg_is_busy(self):
        self.write_ranks(1)
        self.bgg.codes = [202, 429, 503]
        self.run_script()
        self.assertEqual(self.waits, [10, 77, 40])
        self.assertEqual(len(self.saved()["games"]), 1)

    def test_bad_token_stops_at_once(self):
        self.write_ranks(45)
        self.bgg.default_code = 401
        with self.assertRaisesRegex(fetch_bgg.StopRun, "token"):
            self.run_script()
        self.assertEqual(len(self.bgg.calls), 1)

    def test_does_not_follow_redirects(self):
        self.write_ranks(1)
        self.bgg.default_code = 302
        with self.assertRaises(fetch_bgg.StopRun):
            self.run_script()
        self.assertEqual(len(self.bgg.calls), 1)

    def test_outage_keeps_progress_and_old_results(self):
        self.write_ranks(5)
        self.run_script()
        before = self.saved()
        self.write_ranks(100)
        self.bgg.codes = [200]
        self.bgg.default_code = 500
        with self.assertRaisesRegex(fetch_bgg.StopRun, "in a row"):
            self.run_script()
        self.assertEqual(self.saved(), before)
        self.bgg.default_code = 200
        self.bgg.calls.clear()
        self.run_script()
        self.assertEqual(sum(len(ids) for ids, _ in self.bgg.calls), 75)
        self.assertEqual(len(self.saved()["games"]), 100)

    def test_reports_games_bgg_does_not_return(self):
        self.write_ranks(3)
        self.bgg.unknown = {2}
        self.run_script()
        self.assertEqual([g["id"] for g in self.saved()["games"]], [1, 3])
        self.assertIn("Game, 2 (2): BGG didn't return this game", self.report.getvalue())

    def test_failed_refresh_uses_older_details(self):
        self.write_ranks(1)
        self.run_script()
        os.utime(self.raw / "things" / "1.xml", (0, 0))
        self.bgg.default_code = 500
        self.run_script()
        self.assertEqual(len(self.saved()["games"]), 1)
        self.assertIn("older saved details were used: 1", self.report.getvalue())

    def test_reads_zip_file(self):
        with zipfile.ZipFile(self.raw / "boardgames_ranks_2026-12-21.zip", "w") as archive:
            archive.writestr("boardgames_ranks.csv", "\ufeff" + HEADER + "1,Zipped,2020,1,7,8,9,0\n")
        self.run_script()
        self.assertEqual(len(self.saved()["games"]), 1)

    def test_check_downloads_nothing(self):
        self.write_ranks(5)
        self.run_script(check_only=True)
        self.assertEqual(self.bgg.calls, [])
        self.assertFalse((self.root / "data" / "games.json").exists())
        self.assertNotIn("test-token", self.report.getvalue())

    def test_clear_messages_when_something_is_missing(self):
        with self.assertRaisesRegex(fetch_bgg.StopRun, "rankings file"):
            self.run_script()
        self.write_ranks(1)
        (self.root / ".env").write_text("BGG_TOKEN=\n")
        with self.assertRaisesRegex(fetch_bgg.StopRun, "no BGG token"):
            self.run_script()
        (self.raw / "boardgames_ranks.csv").write_text("id,title\n1,x\n")
        with self.assertRaisesRegex(fetch_bgg.StopRun, "columns"):
            self.run_script()


if __name__ == "__main__":
    unittest.main()
