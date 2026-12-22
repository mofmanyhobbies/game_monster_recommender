"""Make a page for reading the rulebook profiles side by side.

    python scripts/show_profiles.py

It writes profile-review.html in the project folder. The page is only for
reading: the profiles themselves are in data/profiles/, one file per game.
"""

import csv
import json
from html import escape

from recommender import BGG_FILE, ROOT, load_bgg

PROFILES = ROOT / "data" / "profiles"
NEW_TRAITS = ROOT / "data" / "own" / "rulebook_traits.csv"
PAGE = ROOT / "profile-review.html"
SCALES = {
    "interaction": ("How much players affect each other", "hardly", "a lot"),
    "luck_vs_skill": ("Luck or skill", "mostly luck", "mostly skill"),
    "downtime": ("Waiting between turns", "hardly any", "a lot"),
}
TEXTS = {"key_decision": "The main decision", "tension": "What makes it exciting",
         "ending": "How it ends", "scoring": "How you score", "notes": "Worth knowing"}
STYLE = """
:root{color-scheme:light dark;--ink:light-dark(#10292d,#e6f6f3);--soft:light-dark(#456064,#a6c5c2);--card:light-dark(#fff,#122d31);--line:light-dark(#d3e6e2,#28494d)}
*{box-sizing:border-box}body{margin:0;padding:24px;font:16px/1.5 system-ui,sans-serif;background:light-dark(#f4faf8,#0a1d20);color:var(--ink)}
h1{margin:0}h2{margin:0;font-size:22px}h3{margin:14px 0 2px;font-size:14px;color:var(--soft)}p{margin:0}.intro{max-width:46em;margin:6px 0 20px}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(330px,100%),1fr));gap:18px;align-items:start}
article{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px}.turn{margin-top:8px}
ul{list-style:none;display:flex;flex-wrap:wrap;gap:6px;padding:0;margin:4px 0 0}li{border-radius:99px;padding:3px 11px;font-size:14px;border:1px solid var(--soft)}
.new{background:#ffd97a;color:#2b2100;border-color:#ffd97a}.gone{border-style:dashed;color:var(--soft)}
.scale{display:grid;grid-template-columns:1fr auto;font-size:14px;margin-top:6px}.dots{letter-spacing:3px}.scale small{grid-column:1/-1;color:var(--soft)}
footer{margin-top:14px;font-size:13px;color:var(--soft)}"""


def read_new_traits(path=NEW_TRAITS):
    """The approved rulebook traits and their explanations."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        return {row["Trait"]: row["Explanation"] for row in csv.DictReader(file)}


def load_profiles(folder=PROFILES):
    found = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]
    return sorted(found, key=lambda p: (p["approved"], p["name"]))  # ones to check come first


def chips(traits, css=""):
    return "<ul>" + "".join(f'<li class="{css}">{escape(t)}</li>' for t in traits) + "</ul>" if traits else "<p>None</p>"


def card(profile, new, bgg):
    ours = profile["traits"]
    parts = [f'<h2>{escape(profile["name"])}</h2><p class="turn">{escape(profile["turn"])}</p>',
             "<h3>New traits</h3>", chips([t for t in ours if t in new], "new"),
             "<h3>Traits we already had</h3>", chips([t for t in ours if t not in new])]
    # Only how-it-plays labels: themes and small rules aren't what a profile checks.
    left_out = [t for t, kind in bgg.items() if kind == "mechanism" and t not in ours]
    if left_out:
        parts += ["<h3>From BGG, but not in this profile</h3>", chips(left_out, "gone")]
    for field, title in TEXTS.items():
        parts.append(f"<h3>{title}</h3><p>{escape(profile[field])}</p>")
    parts.append("<h3>Scores out of 5</h3>")
    for field, (title, low, high) in SCALES.items():
        n = profile[field]
        parts.append(f'<div class="scale"><span>{title}</span><span class="dots" role="img" aria-label="{n} out of 5">'
                     f'{"●" * n}{"○" * (5 - n)}</span><small>1 = {low}, 5 = {high}</small></div>')
    state = "Approved" if profile["approved"] else "Waiting for your approval"
    parts.append(f'<footer>{state}. Confidence: {escape(profile["confidence"])}. Rulebook: {escape(profile["rulebook"])}</footer>')
    return "<article>" + "".join(parts) + "</article>"


def main():
    new, profiles = read_new_traits(), load_profiles()
    bgg = {}
    if BGG_FILE.exists():
        bgg = {g["id"]: g["traits"] for g in load_bgg()}
    cards = "\n".join(card(p, new, bgg.get(p["id"], {})) for p in profiles)
    PAGE.write_text(f"""<!DOCTYPE html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Rulebook profiles to check</title><style>{STYLE}</style></head><body>
<h1>Rulebook profiles</h1>
<p class="intro">{len(profiles)} games. Yellow tags are the new traits. Dashed tags are ones BGG uses that this profile leaves out.</p>
<main>{cards}</main></body></html>""", encoding="utf-8")
    print(f"Wrote {PAGE.name} with {len(profiles)} profiles.")


if __name__ == "__main__":
    main()
