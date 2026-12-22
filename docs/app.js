/* The page itself: search box, filters and results. The matching is in engine.js. */
(() => {
  const MOST_GAMES = 8;
  const TRAITS_SHOWN = 10;
  const RELATIVES_SHOWN = 5;
  const COMPLEXITY = "How hard a game is to learn and play, from 1 (very simple) to 5 (very demanding).";
  const HINT = "Start typing and pick a game from the list.";
  const $ = (id) => document.getElementById(id);

  if (!window.GAME_DATA) {
    $("status").textContent = "The game data didn't load. Please refresh the page.";
    return;
  }
  const engine = GameEngine.create(window.GAME_DATA);
  const box = $("q");
  const list = $("sugg");
  const chosen = [];      // games the visitor has added
  let suggestions = [];
  let highlighted = -1;
  let showingResults = false;

  /* Builds an element. Text is always added as text, never as HTML. */
  function make(tag, options = {}, ...children) {
    const element = document.createElement(tag);
    for (const [key, value] of Object.entries(options)) {
      if (key in element) element[key] = value;
      else element.setAttribute(key, value);
    }
    element.append(...children);
    return element;
  }
  const listOf = (className, items) => make("ul", { className }, ...items.map((item) => make("li", {}, item)));

  /* ---------- Pop-out explanations ---------- */
  const glossary = window.GAME_DATA.glossary || {};
  const tip = $("tip");
  let tipOwner = null;    // the button whose explanation is showing
  let wasOpen = null;     // set when a press closes a pop-out, so the click doesn't reopen it

  tip.addEventListener("toggle", (event) => {
    if (event.newState !== "closed") return;
    tipOwner?.setAttribute("aria-expanded", "false");
    tipOwner = null;
  });

  function explain(button, title, text, labels = []) {
    if (wasOpen === button) return;
    if (tip.matches(":popover-open")) tip.hidePopover();
    tipOwner?.setAttribute("aria-expanded", "false");
    $("tipTitle").textContent = title;
    $("tipText").textContent = text;
    $("tipLabel").textContent = labels.length ? `BoardGameGeek calls this: ${labels.join(" / ")}` : "";
    $("tipLabel").hidden = !labels.length;
    tip.showPopover();
    // Below the button if there's room, or above it, and never off the side.
    const spot = button.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const below = spot.bottom + 8 + tip.offsetHeight <= innerHeight || spot.top < tip.offsetHeight + 8;
    tip.style.left = `${Math.max(12, Math.min(spot.left, width - tip.offsetWidth - 12)) + scrollX}px`;
    tip.style.top = `${(below ? spot.bottom + 8 : spot.top - tip.offsetHeight - 8) + scrollY}px`;
    tip.focus({ preventScroll: true });
    tipOwner = button;
    button.setAttribute("aria-expanded", "true");
  }

  /* Text that opens an explanation when pressed. */
  function term(title, text, labels, shown = title) {
    const button = make("button", { type: "button", className: "term", "aria-haspopup": "dialog", "aria-expanded": "false" }, shown);
    button.addEventListener("pointerdown", () => { wasOpen = tipOwner === button ? button : null; });
    button.addEventListener("click", () => { explain(button, title, text, labels); wasOpen = null; });
    return button;
  }

  /* A trait, with a pop-out if we have an explanation for it. */
  function traitItem(trait, before = "") {
    const [text, labels] = glossary[trait] || [];
    return text ? term(trait, text, labels, before + trait) : before + trait;
  }

  function hint(text = HINT, warn = false) {
    $("hint").textContent = text;
    $("hint").classList.toggle("warn", warn);
  }

  /* ---------- Expansions in the search box ---------- */
  // Each expansion once, with its best-ranked base game.
  const expansionIndex = new Map();
  for (const game of engine.games) {
    for (const [id, name, year] of window.EXPANSIONS?.[game.id] || []) {
      if (!expansionIndex.has(id)) expansionIndex.set(id, { game, name, year, search: GameEngine.simplify(name) });
    }
  }

  function findExpansions(text) {
    const wanted = GameEngine.simplify(text);
    if (wanted.length < 3) return [];
    return [...expansionIndex.values()].filter((e) => e.search.includes(wanted))
      .sort((a, b) => (b.search === wanted) - (a.search === wanted) || b.search.startsWith(wanted) - a.search.startsWith(wanted));
  }

  /* For an expansion we don't know: "Catan: Something" probably belongs to Catan. */
  function likelyBase(text) {
    const typed = text.toLowerCase();
    if (!/[:–-]|expansion/.test(typed)) return null;
    return engine.games.filter((g) => g.name.length > 3 && typed.startsWith(g.name.toLowerCase())
      && /^[\s:–-]/.test(typed.slice(g.name.length))).sort((a, b) => b.name.length - a.name.length)[0];
  }

  /* ---------- Search box ---------- */
  function closeList() {
    list.replaceChildren();
    suggestions = [];
    highlight(-1);
    box.setAttribute("aria-expanded", "false");
  }

  function highlight(number) {
    highlighted = number;
    [...list.children].forEach((item, i) => item.setAttribute("aria-selected", String(i === number)));
    if (number >= 0) {
      box.setAttribute("aria-activedescendant", `option${number}`);
      list.children[number].scrollIntoView({ block: "nearest" });
    } else box.removeAttribute("aria-activedescendant");
  }

  function openList() {
    suggestions = [
      ...engine.suggest(box.value, 8, new Set(chosen.map((g) => g.id))).map((game) => ({ game })),
      ...findExpansions(box.value).map(({ game, name }) => ({ game, expansion: name })),
    ].slice(0, 8);
    list.replaceChildren(...suggestions.map(({ game, expansion }, i) =>
      make("li", { id: `option${i}`, role: "option", "aria-selected": "false" },
        `${expansion || game.name} `, make("small", {}, expansion ? `expansion for ${game.name}` : String(game.year || "")))));
    highlight(-1);
    box.setAttribute("aria-expanded", String(suggestions.length > 0));
  }

  /* ---------- Chosen games ---------- */
  function addGame(game, expansion) {
    const already = chosen.includes(game);
    if (!already && chosen.length >= MOST_GAMES) {
      hint(`You can add up to ${MOST_GAMES} games. Remove one to add another.`, true);
      return false;
    }
    if (!already) chosen.push(game);
    box.value = "";
    closeList();
    if (expansion) hint(`${expansion} is an expansion for ${game.name}, ${already ? "which is already on your list" : `so we've added ${game.name}`}.`);
    else hint();
    showChosen();
    return true;
  }

  const addSuggestion = ({ game, expansion }) => addGame(game, expansion);

  /* Adds what's typed, if it can only mean one game. */
  function addTyped() {
    const text = box.value.trim();
    if (!text) return true;
    const matches = engine.suggest(text, 2);
    const exact = matches[0]?.search === GameEngine.simplify(text);
    const expansions = findExpansions(text);
    const exactExpansion = expansions[0]?.search === GameEngine.simplify(text);
    if (exact || (matches.length === 1 && !expansions.length)) return addGame(matches[0]);
    if (exactExpansion || (!matches.length && expansions.length === 1)) return addGame(expansions[0].game, expansions[0].name);
    if (matches.length || expansions.length) {
      openList();
      hint(`More than one game matches "${text}". Pick one from the list.`, true);
    } else {
      const base = likelyBase(text);
      hint(`We don't have "${text}" yet. ${base ? `If it's an expansion, try ${base.name} instead.` : "Check the spelling or try another game."}`, true);
    }
    return false;
  }

  function showChosen() {
    $("chips").replaceChildren(...chosen.map((game, i) => {
      const remove = make("button", { type: "button", "aria-label": `Remove ${game.name}` }, "×");
      remove.addEventListener("click", () => {
        chosen.splice(i, 1);
        hint();
        showChosen();
        ($("chips").querySelectorAll("button")[Math.min(i, chosen.length - 1)] || box).focus();
      });
      return make("span", { className: "chip" }, game.name, remove);
    }));
    $("goBtn").disabled = !chosen.length;
  }

  /* ---------- BGG collection ---------- */
  let mine = new Map();   // the visitor's collection by BGG number, once imported
  let mixes = [];         // favourites still to be used as a starting point

  function isHidden(id) {
    const item = mine.get(id);
    return Boolean(item && ((item.owned && $("hideOwned").checked) || (item.other && $("hideOther").checked)));
  }

  function note(text = "", warn = false) {
    $("importNote").textContent = text;
    $("importNote").classList.toggle("warn", warn);
  }

  function favouriteGames() {
    return Collection.favourites([...mine.values()].filter((item) => engine.byId.has(item.id)));
  }

  function useCollection(found) {
    mine = new Map((found || []).map((item) => [item.id, item]));
    mixes = [];
    $("importBox").hidden = Boolean(found);
    $("importedBox").hidden = !found;
    if (found) {
      const games = found.filter((item) => !item.expansion);
      const owned = games.filter((item) => item.owned);
      const known = owned.filter((item) => engine.byId.has(item.id));
      const count = (list, word) => `${list.length.toLocaleString("en-GB")} ${word}${list.length === 1 ? "" : "s"}`;
      const extras = found.length > games.length ? ` and ${count(found.filter((item) => item.expansion), "expansion")}` : "";
      $("importSummary").textContent = `We read ${count(games, "game")}${extras}. You own ${count(owned, "game")}, and we have details for ${known.length.toLocaleString("en-GB")} of them.`;
      $("hideOtherLabel").hidden = !found.some((item) => item.other);
      $("favouritesBtn").disabled = !favouriteGames().length;
      note($("favouritesBtn").disabled ? "To use your favourites, rate some games 7 or more on BGG and import a new file." : "");
    }
    if (showingResults && chosen.length) showResults();
  }

  async function importFile() {
    const file = $("importFile").files[0];
    $("importFile").value = ""; // so the same file can be picked again
    if (!file) return;
    try {
      if (file.size > 20e6) throw new Error("That file is too big to be a BGG collection.");
      useCollection(Collection.parse(await file.text()));
      $("favouritesBtn").focus();
    } catch (error) { note(error.message, true); }
  }

  /* One favourite and the two others most like it. A few similar games give much
     better matches than a big mixture. Each press starts from another favourite,
     working down from the highest rated. */
  function useFavourites() {
    const favourites = favouriteGames();
    if (!mixes.length) {
      mixes = favourites.map((item) => ({ ...item, order: Math.random() }))
        .sort((a, b) => b.rating - a.rating || a.order - b.order);
    }
    const start = engine.byId.get(mixes.shift().id);
    const ids = new Set(favourites.map((item) => item.id));
    const alike = engine.recommend([start], { count: 2, allow: (game) => ids.has(game.id) }).picks;
    mixes = mixes.filter((item) => !alike.some((pick) => pick.game.id === item.id)); // for more variety
    chosen.splice(0, chosen.length, start, ...alike.map((pick) => pick.game));
    box.value = "";
    hint();
    showChosen();
    note(favourites.length > 1 ? "Press it again to start from a different favourite." : "");
    showResults();
    scrollToResults();
  }

  $("importBtn").addEventListener("click", () => $("importFile").click());
  $("importFile").addEventListener("change", importFile);
  $("favouritesBtn").addEventListener("click", useFavourites);
  for (const id of ["hideOwned", "hideOther"]) {
    $(id).addEventListener("change", () => { if (showingResults && chosen.length) showResults(); });
  }
  $("remember").addEventListener("change", () => {
    if (!$("remember").checked) {
      Collection.forget();
      note("We won't remember it. It will be gone when you close this page.");
    } else if (Collection.save([...mine.values()])) note("Remembered on this device.");
    else {
      $("remember").checked = false;
      note("Your browser wouldn't let us save it.", true);
    }
  });
  $("forgetBtn").addEventListener("click", () => {
    Collection.forget();
    $("remember").checked = false;
    $("hideOwned").checked = true;
    $("hideOther").checked = false;
    useCollection(null);
    note("Your collection has been forgotten.");
    $("importBtn").focus();
  });

  /* ---------- Results ---------- */
  function readFilters() {
    const players = $("fPlayers").value;
    return {
      players: players ? players.split("-").map(Number) : null,
      maxTime: Number($("fTime").value) || null,
      complexity: $("fWeight").value || null,
      count: Number($("fCount").value),
      allow: (game) => !isHidden(game.id),
    };
  }

  function range(low, high, unit) {
    if (!low && !high) return "";
    const text = !low || !high || low === high ? String(low || high) : `${low}–${high}`;
    return `${text} ${unit}${text === "1" ? "" : "s"}`;
  }

  function showCommon(result) {
    const inAll = (trait) => chosen.every((g) => g.traits.has(trait));
    const traits = result.commonGround.filter(inAll).slice(0, TRAITS_SHOWN);
    const standout = result.commonGround.filter((t) => !inAll(t)).slice(0, TRAITS_SHOWN);
    const one = chosen.length === 1;
    const title = one ? `How ${chosen[0].name} plays` : "What your games have in common";
    const they = chosen.length === 2 ? "Both" : "They all";
    let text = `${they} have ${GameEngine.joinWords(traits)}.`;
    if (one) text = "We looked for games with as many of these as possible. Rarer ones count for more.";
    else if (!result.shared) {
      text = traits.length ? `${they} have ${GameEngine.joinWords(traits)}, but not much else in common. So we also looked for the most distinctive parts of each.`
        : "We couldn't find anything these games have in common, so we looked for games that blend the most distinctive parts of each.";
    }

    const parts = [make("h2", {}, title), make("p", {}, text)];
    if (traits.length) parts.push(listOf("traits", traits.map((t) => traitItem(t))));
    if (standout.length) {
      parts.push(make("h3", {}, "What makes each one stand out"), listOf("traits standout", standout.map((t) => {
        const from = GameEngine.joinWords(chosen.filter((g) => g.traits.has(t)).map((g) => g.name));
        return make("span", {}, traitItem(t), make("small", {}, ` ${from}`));
      })));
    }
    if ([...traits, ...standout].some((t) => glossary[t]?.[0])) {
      parts.push(make("p", { className: "tip-hint" }, "New to board games? Press any underlined phrase to see what it means."));
    }
    parts.push(make("details", {}, make("summary", {}, one ? "Everything we know about how it plays" : "How each game plays"),
      make("div", { className: "results compare" }, ...chosen.map(chosenTile))));
    $("common").replaceChildren(...parts);
    $("common").hidden = !traits.length && !standout.length;
  }

  /* The top of every tile: title, players, time and complexity. */
  function basics(game) {
    const heading = make("h3", {}, game.name);
    if (game.year) heading.append(" ", make("span", {}, `(${game.year})`));
    const facts = [range(game.minPlayers, game.maxPlayers, "player"), game.time ? `${game.time} min` : ""];
    const parts = [heading, listOf("meta", facts.filter(Boolean))];
    if (game.weight) {
      const bar = make("b");
      bar.style.width = `${Math.min(100, (game.weight / 5) * 100)}%`;
      parts.push(make("div", { className: "weight" }, term("Complexity", COMPLEXITY), make("i", {}, bar), `${game.weight.toFixed(1)}/5`));
    }
    return make("div", { className: "card-top" }, ...parts);
  }

  /* One of the visitor's own games, for comparing with the recommendations.
     Traits all their games share come first, with a tick. */
  function chosenTile(game) {
    const all = engine.bestWorded(engine.rankedTraits(game), chosen);
    const shared = chosen.length > 1 ? all.filter((t) => chosen.every((g) => g.traits.has(t))) : [];
    const rest = all.filter((t) => !shared.includes(t));
    const tags = listOf("matched", [...shared.map((t) => traitItem(t, "✓ ")), ...rest.map((t) => traitItem(t))]);
    [...tags.children].slice(shared.length).forEach((item) => item.classList.add("other"));
    return make("article", { className: "card" }, basics(game), tags);
  }

  function card({ game, matched, reason }, i) {
    const parts = [make("span", { className: "rank" }, `#${i + 1}`), basics(game),
      listOf("matched", matched.map((trait) => traitItem(trait, "✓ "))), make("p", {}, reason)];
    if (game.id) {
      parts.push(make("a", { href: `https://boardgamegeek.com/boardgame/${game.id}`, target: "_blank", rel: "noopener",
        "aria-label": `${game.name} on BoardGameGeek (opens in a new tab)` }, "See it on BoardGameGeek ↗"));
    }
    return make("article", { className: "card" }, ...parts);
  }

  const bggLink = (id, name) => make("a", { href: `https://boardgamegeek.com/boardgame/${id}`, target: "_blank", rel: "noopener",
    "aria-label": `${name} on BoardGameGeek (opens in a new tab)` }, name);

  /* Expansions and other versions of the chosen games. */
  function showMore() {
    const listed = new Set([...chosen.map((g) => g.id), ...[...mine.keys()].filter(isHidden)]);
    const links = (games) => games.map(({ id, name, year }) => {
      listed.add(id);
      return make("span", {}, bggLink(id, name), year ? ` (${year})` : "");
    });
    const blocks = [];
    let anyExpansions = false;
    for (const game of chosen) {
      const expansions = (window.EXPANSIONS?.[game.id] || []).map(([id, name, year]) => ({ id, name, year }))
        .filter(({ id }) => !isHidden(id));
      const relatives = engine.relatives(game).filter((g) => !listed.has(g.id)).slice(0, RELATIVES_SHOWN);
      const parts = [];
      anyExpansions ||= expansions.length > 0;
      if (expansions.length) parts.push(make("h4", {}, "Expansions"), listOf("links", links(expansions)));
      if (relatives.length) parts.push(make("h4", {}, "Other versions and relatives"), listOf("links", links(relatives)));
      if (parts.length) blocks.push(make("article", { className: "add-on" }, make("h3", {}, game.name), ...parts));
    }
    $("moreGames").replaceChildren(...blocks);
    $("more").hidden = !blocks.length;
    $("moreNote").hidden = !anyExpansions;
    $("moreText").textContent = anyExpansions
      ? "You might not need a new game. An expansion adds more to one you already love."
      : "If you want more of the same, try another version of a game you already love.";
    if (blocks.length) {
      $("common").append(make("p", { className: "jump" },
        make("a", { href: "#more" }, `See ${anyExpansions ? "expansions for" : "other versions of"} your ${chosen.length === 1 ? "game" : "games"} ↓`)));
    }
  }

  function showResults() {
    const result = engine.recommend(chosen, readFilters());
    const names = GameEngine.joinWords(chosen.map((g) => g.name));
    const total = result.picks.length;
    showingResults = true;
    showCommon(result);
    $("status").textContent = total ? `${total} ${total === 1 ? "game" : "games"} like ${names}` : `No matches for ${names}`;
    $("results").replaceChildren(...(total ? result.picks.map(card)
      : [make("div", { className: "empty" }, `Nothing matches with those filters. Try loosening the players, time or complexity${mine.size ? ", or showing games you own" : ""}.`)]));
    showMore();
  }

  function scrollToResults() {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    $("status").scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
  }

  /* ---------- Wiring it up ---------- */
  box.addEventListener("input", () => { hint(); openList(); });
  box.addEventListener("blur", () => setTimeout(closeList, 150));
  box.addEventListener("keydown", (event) => {
    const last = suggestions.length - 1;
    if (event.key === "ArrowDown" && last >= 0) highlight(highlighted < last ? highlighted + 1 : 0);
    else if (event.key === "ArrowUp" && last >= 0) highlight(highlighted > 0 ? highlighted - 1 : last);
    else if (event.key === "Escape") closeList();
    else if (event.key === "Enter" && box.value.trim()) {
      if (highlighted >= 0) addSuggestion(suggestions[highlighted]);
      else addTyped();
    } else return;
    event.preventDefault();
  });
  list.addEventListener("mousedown", (event) => {
    event.preventDefault(); // keeps the cursor in the search box
    const item = event.target.closest("li");
    if (item) addSuggestion(suggestions[[...list.children].indexOf(item)]);
  });
  $("addBtn").addEventListener("click", () => { box.focus(); addTyped(); });
  $("form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!addTyped() || !chosen.length) return;
    showResults();
    scrollToResults();
  });
  for (const id of ["fPlayers", "fTime", "fWeight", "fCount"]) {
    $(id).addEventListener("change", () => { if (showingResults && chosen.length) showResults(); });
  }

  const amount = engine.games.length.toLocaleString("en-GB");
  if (window.GAME_DATA.source === "bgg") {
    $("source").textContent = `Covers ${amount} games.`;
    $("bgg").hidden = false; // BGG requires its logo wherever its data is used
  } else $("source").textContent = `Test version covering ${amount} games. Play times and complexity are approximate.`;
  hint();
  const remembered = Collection.load();
  if (remembered) {
    $("remember").checked = true;
    useCollection(remembered);
  }

  /* "Games like..." pages link here with a game's number, such as #game=266192. */
  function addFromLink() {
    const game = engine.byId.get(Number(/^#game=(\d+)$/.exec(location.hash)?.[1]));
    if (!game || !addGame(game)) return;
    hint(`We've added ${game.name}. Add another game you love, then press Recommend games.`);
    box.focus();
  }
  addEventListener("hashchange", addFromLink);
  addFromLink();
})();
