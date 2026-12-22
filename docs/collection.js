/* Reads a visitor's BGG collection file. Everything stays in their browser:
   nothing here sends anything anywhere. From each row we keep only the game's
   number, the visitor's rating, whether they own it and whether it's an
   expansion. Notes, prices and everything else in the file are ignored. */

const Collection = (() => {
  const KEY = "game-monster-collection";
  const FAVOURITE = 8;         // rated this or more
  const NEARLY = 7;            // used if there are too few favourites
  const ENOUGH = 3;

  /* Splits CSV text into rows of cells, allowing for quotes, commas and line breaks inside cells. */
  function readRows(text) {
    const separator = /^[^\n]*,/.test(text) ? "," : ";"; // some spreadsheets save with semicolons
    const rows = [];
    let row = [];
    let cell = "";
    let quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += '"'; i++; }
        else quoted = false;
      } else if (c === '"') quoted = true;
      else if (c === separator) { row.push(cell); cell = ""; }
      else if (c === "\n") { rows.push([...row, cell]); row = []; cell = ""; }
      else if (c !== "\r") cell += c;
    }
    if (cell || row.length) rows.push([...row, cell]);
    return rows;
  }

  /* Returns the items in the file, or throws an Error with a message to show the visitor. */
  function parse(text) {
    const [first = [], ...rows] = readRows(text.replace(/^\uFEFF/, ""));
    const columns = first.map((name) => name.trim().toLowerCase());
    if (!columns.includes("objectid") || !columns.includes("own")) {
      throw new Error("That doesn't look like a BGG collection file. It should be the CSV file you download from your collection page.");
    }
    const items = new Map();
    for (const cells of rows) {
      const get = (name) => (cells[columns.indexOf(name)] || "").trim();
      const id = Number(get("objectid"));
      if (!Number.isInteger(id) || id < 1) continue;
      const before = items.get(id) || { id, rating: 0, owned: false, other: false, expansion: false }; // the same game can be listed twice
      items.set(id, {
        id,
        rating: Math.max(before.rating, Math.min(10, Number(get("rating")) || 0)),
        owned: before.owned || get("own") === "1",
        other: before.other || ["wishlist", "prevowned", "preordered"].some((name) => get(name) === "1"),
        expansion: get("itemtype") === "expansion",
      });
    }
    if (!items.size) throw new Error("We couldn't find any games in that file.");
    return [...items.values()];
  }

  /* The visitor's best-rated games, highest first. */
  function favourites(items) {
    const best = items.filter((item) => item.rating >= FAVOURITE);
    const list = best.length >= ENOUGH ? best : items.filter((item) => item.rating >= NEARLY);
    return list.sort((a, b) => b.rating - a.rating);
  }

  /* ---------- Remembering it on this device, only if asked ---------- */
  function save(items) {
    try {
      const rows = items.map((item) => [item.id, item.rating, Number(item.owned), Number(item.other), Number(item.expansion)]);
      localStorage.setItem(KEY, JSON.stringify(rows));
      return true;
    } catch { return false; } // storage is full or switched off
  }

  function load() {
    try {
      const items = JSON.parse(localStorage.getItem(KEY)).map(([id, rating, owned, other, expansion]) =>
        ({ id: Number(id), rating: Number(rating), owned: !!owned, other: !!other, expansion: !!expansion }));
      return items.length ? items : null;
    } catch { return null; }
  }

  function forget() {
    try { localStorage.removeItem(KEY); } catch { /* nothing was stored */ }
  }

  return { parse, favourites, save, load, forget };
})();
