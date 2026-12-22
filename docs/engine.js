/* The matching engine, in the visitor's browser.

   This is the same method as scripts/recommender.py, which explains it in
   full. If you change one, change the other, then run scripts/build_site.py and
   open tests/engine_check.html to confirm they still agree. */

const GameEngine = (() => {
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const tidy = (n) => Math.round(n * 1e9) / 1e9;
  const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

  function simplify(title) {
    return title.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N}]/gu, "");
  }

  function joinWords(words) {
    if (words.length < 2) return words.join("");
    return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
  }

  /* Turn the packaged data back into games. traits is a Map of label to kind. */
  function unpack(data) {
    return data.games.map(([id, name, year, minPlayers, maxPlayers, time, weight, traits, series = []]) => ({
      id, name, year, minPlayers, maxPlayers, time, weight, series,
      search: simplify(name),
      traits: new Map(traits.map((number) => data.traits[number])),
    }));
  }

  /* How far a game falls outside the range the chosen games cover. */
  function outsideRange(game, chosen, field, scale = (n) => n) {
    const known = chosen.filter((g) => g[field]).map((g) => scale(g[field]));
    if (!known.length || !game[field]) return 0;
    const value = scale(game[field]);
    return Math.max(Math.min(...known) - value, value - Math.max(...known), 0);
  }

  function compareWeight(game, chosen) {
    const known = chosen.filter((g) => g.weight).map((g) => g.weight);
    if (!known.length || !game.weight) return "";
    if (game.weight > Math.max(...known) + 0.5) return ", but is more complex";
    if (game.weight < Math.min(...known) - 0.5) return ", but is simpler";
    return ", at a similar complexity";
  }

  function create(data) {
    const S = data.settings;
    const games = unpack(data);
    const counts = new Map();
    for (const game of games) {
      for (const trait of game.traits.keys()) counts.set(trait, (counts.get(trait) || 0) + 1);
    }
    const rarity = new Map([...counts].map(([t, n]) => [t, Math.log(games.length / n)]));
    const value = (game, trait) => rarity.get(trait) * S.KIND_STRENGTH[game.traits.get(trait)];

    function rankedTraits(game, traits = [...game.traits.keys()]) {
      return [...traits].sort((a, b) => tidy(value(game, b)) - tidy(value(game, a)) || byText(a, b));
    }

    function commonGround(chosen) {
      const first = chosen[0];
      if (chosen.length === 1) return [true, rankedTraits(first)];
      const shared = [...first.traits.keys()].filter((t) => chosen.every((g) => g.traits.has(t)));
      const sharedValue = sum(shared.map((t) => value(first, t)));
      const typical = sum(chosen.flatMap((g) => [...g.traits.keys()].map((t) => value(g, t)))) / chosen.length;
      const aboutPlay = shared.some((t) => !["theme", "detail"].includes(first.traits.get(t)));
      if (aboutPlay && sharedValue >= S.SHARED_ENOUGH * typical) return [true, rankedTraits(first, shared)];
      return [false, [...new Set([...rankedTraits(first, shared), ...chosen.flatMap((g) => rankedTraits(g).slice(0, 2))])]];
    }

    /* For each chosen game, how much each of its traits matters. */
    function importance(chosen, shared) {
      return chosen.map((game) => {
        const table = new Map();
        for (const [trait, kind] of game.traits) {
          const others = chosen.filter((g) => g.traits.has(trait)).length - 1;
          const aboutPlay = !S.MINOR_KINDS.includes(kind);
          const boost = others && (shared || aboutPlay) ? (S.SHARED_BOOST * others) / (chosen.length - 1) : 0;
          table.set(trait, value(game, trait) * (1 + boost));
        }
        return table;
      });
    }

    function scoreGame(game, chosen, tables) {
      const coverage = tables.map((table) => {
        const total = sum([...table.values()]);
        const matched = sum([...table].filter(([t]) => game.traits.has(t)).map(([, v]) => v));
        return total ? matched / total : 0;
      });
      const average = sum(coverage) / coverage.length;
      let score = S.WORST_MATCH_SHARE * Math.min(...coverage) + (1 - S.WORST_MATCH_SHARE) * average;
      if (!score) return 0;

      const own = [...game.traits.keys()];
      const everything = sum(own.map((t) => value(game, t)));
      const related = sum(own.filter((t) => tables.some((table) => table.has(t))).map((t) => value(game, t)));
      score *= 1 - S.FOCUS_SHARE + S.FOCUS_SHARE * (everything ? related / everything : 0);

      const jump = outsideRange(game, chosen, "weight");
      score -= S.WEIGHT_PENALTY * jump;
      if (jump && game.weight > Math.max(...chosen.filter((g) => g.weight).map((g) => g.weight))) {
        score -= S.HEAVIER_PENALTY * jump ** 2;
      }
      score -= S.TIME_PENALTY * outsideRange(game, chosen, "time", Math.log2);
      return tidy(score);
    }

    /* The traits a pick shares, and a sentence built only from them. */
    function explain(game, chosen, tables) {
      const weights = new Map();
      for (const table of tables) {
        for (const [trait, v] of table) {
          if (game.traits.has(trait)) weights.set(trait, Math.max(v, weights.get(trait) || 0));
        }
      }
      const ordered = [...weights.keys()].sort((a, b) => tidy(weights.get(b)) - tidy(weights.get(a)) || byText(a, b));

      const matched = [];
      for (const table of tables) {
        const best = ordered.find((t) => table.has(t));
        if (best && !matched.includes(best)) matched.push(best);
      }
      for (const trait of ordered) {
        if (matched.length >= Math.max(3, chosen.length)) break;
        if (!matched.includes(trait)) matched.push(trait);
      }
      matched.sort((a, b) => ordered.indexOf(a) - ordered.indexOf(b));

      const parts = matched.map((trait) => {
        const sources = chosen.filter((g) => g.traits.has(trait)).map((g) => g.name);
        return sources.length < chosen.length ? `${trait} (like ${joinWords(sources)})` : trait;
      });
      let reason = `Has ${joinWords(parts)}${compareWeight(game, chosen)}.`;
      const missing = chosen.filter((g, i) => ![...tables[i].keys()].some((t) => game.traits.has(t)));
      if (missing.length) reason += ` Doesn't share anything with ${joinWords(missing.map((g) => g.name))}.`;
      return { matched, reason };
    }

    /* The best picks, without letting one series fill the list. Other versions
       of the chosen games are left out: see relatives() below. */
    function limitSeries(sorted, count, chosen) {
      const picks = [];
      const used = new Map(chosen.flatMap((g) => g.series.map((s) => [s, S.SERIES_LIMIT])));
      for (const pick of sorted) {
        if (picks.length === count) break;
        if (pick.game.series.some((s) => (used.get(s) || 0) >= S.SERIES_LIMIT)) continue;
        for (const s of pick.game.series) used.set(s, (used.get(s) || 0) + 1);
        picks.push(pick);
      }
      return picks;
    }

    function passes(game, { players, maxTime, complexity }) {
      if (players) {
        const [fewest, most] = players;
        if (!game.minPlayers || !game.maxPlayers) return false;
        if (game.maxPlayers < fewest || game.minPlayers > most) return false;
      }
      if (maxTime && (!game.time || game.time > maxTime)) return false;
      if (complexity) {
        if (!game.weight) return false;
        const band = game.weight <= S.LIGHT_UP_TO ? "light" : game.weight < S.HEAVY_FROM ? "medium" : "heavy";
        if (band !== complexity) return false;
      }
      return true;
    }

    function recommend(chosen, { count = 8, ...filters } = {}) {
      const [shared, ground] = commonGround(chosen);
      const tables = importance(chosen, shared);
      const ids = new Set(chosen.map((g) => g.id));
      const scored = games
        .filter((g) => !ids.has(g.id) && passes(g, filters))
        .map((game) => ({ game, score: scoreGame(game, chosen, tables) }))
        .filter((pick) => pick.score > 0)
        .sort((a, b) => b.score - a.score || byText(a.game.name, b.game.name));
      const picks = limitSeries(scored, count, chosen)
        .map((pick) => ({ ...pick, ...explain(pick.game, chosen, tables) }));
      return { shared, commonGround: ground, picks };
    }

    /* Other versions of a game, such as Wingspan Asia for Wingspan. */
    function relatives(game) {
      return games.filter((g) => g.id !== game.id && g.series.some((s) => game.series.includes(s)));
    }

    /* Games whose title contains the text: best matches first. */
    function suggest(text, limit = 8, exclude = new Set()) {
      const wanted = simplify(text);
      if (!wanted) return [];
      const found = [];
      games.forEach((game, order) => {
        if (exclude.has(game.id)) return;
        const at = game.search.indexOf(wanted);
        if (at >= 0) found.push({ game, order, rank: game.search === wanted ? 0 : at === 0 ? 1 : 2 });
      });
      return found.sort((a, b) => a.rank - b.rank || a.order - b.order).slice(0, limit).map((f) => f.game);
    }

    return { games, byId: new Map(games.map((g) => [g.id, g])), recommend, relatives, suggest, rankedTraits };
  }

  return { create, joinWords, simplify };
})();
