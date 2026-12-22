"""Safety checks for the public website and for secrets."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from fetch_bgg import read_token  # noqa: E402

DOCS = ROOT / "docs"
CODE = [DOCS / "app.js", DOCS / "engine.js", DOCS / "collection.js"]
PAGE = (DOCS / "index.html").read_text(encoding="utf-8")


def packaged(name):
    """The data inside one of the docs/data files."""
    text = (DOCS / "data" / name).read_text(encoding="utf-8")
    return json.loads(text.partition("=")[2].rstrip().rstrip(";"))


class SafetyTests(unittest.TestCase):
    def test_page_only_runs_our_own_files(self):
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', PAGE).group(1)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("unsafe", policy)
        for tag in re.findall(r"<(?:script|img|source|link)[^>]*>", PAGE):
            if 'rel="canonical"' not in tag:
                self.assertNotRegex(tag, r'(?:src|srcset|href)="(?:https?:)?//', tag)
        self.assertNotRegex(PAGE, r"<script(?![^>]*src=)")
        self.assertNotRegex(PAGE, r"<[^>]+\son[a-z]+=")

    def test_names_can_never_be_run_as_code(self):
        risky = (r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|"
                 r"DOMParser|srcdoc|javascript:")
        for path in CODE:
            self.assertNotRegex(path.read_text(encoding="utf-8"), risky, path.name)

    def test_nothing_is_sent(self):
        for path in CODE:
            self.assertNotRegex(path.read_text(encoding="utf-8"),
                                r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|document\.cookie", path.name)

    def test_only_a_collection_is_stored_and_only_if_asked(self):
        code = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        for name, text in code.items():
            self.assertNotRegex(text, r"sessionStorage|indexedDB", name)
            if name != "collection.js":
                self.assertNotIn("localStorage", text, name)
        self.assertEqual(code["collection.js"].count("localStorage.setItem(KEY"), 1)
        self.assertEqual(code["app.js"].count("Collection.save("), 1)
        self.assertNotRegex(PAGE, r'id="remember"[^>]*checked')

    def test_ids_used_in_links_are_numbers(self):
        self.assertTrue(all(type(game[0]) is int for game in packaged("games.js")["games"]))
        for expansions in packaged("expansions.js").values():
            self.assertTrue(all(type(e[0]) is int for e in expansions))

    def test_new_tab_links_are_isolated(self):
        text = "".join(path.read_text(encoding="utf-8") for path in CODE)
        self.assertEqual(text.count('target: "_blank"'), text.count('target: "_blank", rel: "noopener"'))

    def test_no_private_files_or_token_in_git(self):
        git = "git" if sys.platform != "win32" else r"C:\Program Files\Git\cmd\git.exe"
        try:
            listed = subprocess.run([git, "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git isn't available")
        names = [name for name in listed.stdout.decode("utf-8").split("\0") if name]
        private = re.compile(r"^(\.env$|data/raw/|data/games\.json|rulebooks/|assets/|\.claude/|BRIEF|CHARACTERS|CLAUDE)")
        self.assertEqual([name for name in names if private.match(name)], [])
        token = read_token(ROOT / ".env").encode()
        if token:
            found = [n for n in names if (ROOT / n).exists() and token in (ROOT / n).read_bytes()]
            self.assertEqual(found, [], "The BGG token is in these files")


if __name__ == "__main__":
    unittest.main()
