// The sort of a records list as ONE control: an entry per key, and ↓ ↑ random beside it. A sort is text, spelled the same
// in every app: `<key>` lowest first, `-<key>` highest first (no key: the list's own order, either way), `?<seed>` a
// random order — the seed keeps it the same page after page and after a reload. The server orders a random sort by
// `portail.query.random_seed` and `portail.query.shuffled`.
//
// A page loads this script after `portail/shell.js` and hands the control its keys, its sort and its apply:
//
//   const control = Portail.sort(element, {
//     keys: () => [{ key: "", label: "dataset order" }, { key: "od.score", label: "od score" }],
//     sort: () => "-od.score",     // the sort the page applies now
//     apply: (text) => …,          // apply this sort the page's own way
//   });
//   control.draw();                // again whenever the keys or the sort change
//
// Picking a key keeps the direction lit. random shuffles — again, another order — and greys the keys until ↓ or ↑ sorts by
// the key shown. A sort naming a key the keys do not hold (yet) gets an entry of its own, so the control never names
// another order than the list's. `Portail.sortOf(text)` and `Portail.sortText(sort)` read and write the spelling for
// a page that keeps its sort in pieces.
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  const esc = (text) => Portail.escape(text);
  const RANDOM = "?";

  // `{key, order, seed}` of a sort's text: order "up", "down" or "random" (whose key is null).
  Portail.sortOf = (text) => {
    const sort = String(text || "").trim();
    if (sort.startsWith(RANDOM)) return { key: null, order: "random", seed: sort.slice(RANDOM.length) };
    if (sort.startsWith("-")) return { key: sort.slice(1), order: "down", seed: null };
    return { key: sort, order: "up", seed: null };
  };

  // The text of `{key, order, seed}`: the one spelling `Portail.sortOf` reads.
  Portail.sortText = ({ key, order, seed }) => (
    order === "random" ? `${RANDOM}${seed}` : `${order === "down" ? "-" : ""}${key || ""}`);

  const ORDERS = [
    ["down", "↓", "highest first — the list's own order: the last first"],
    ["up", "↑", "lowest first — the list's own order: the first first"],
    // A word: the shuffle glyphs (⤨, ⤮) are drawn too small to read at a list's font size, or not at all.
    ["random", "random", "a random order — again: another one"],
  ];

  Portail.sort = (element, options) => {
    let shown = null;  // the key the list shows: the one sorted by, kept while the order is random

    function draw() {
      const now = Portail.sortOf(options.sort());
      const keys = [...(options.keys() || [])];
      if (now.key !== null && !keys.some((k) => k.key === now.key)) keys.push({ key: now.key, label: now.key });
      if (now.key !== null) shown = now.key;
      else if (!keys.some((k) => k.key === shown)) shown = keys.length ? keys[0].key : "";
      element.classList.add("portail-sort");
      element.innerHTML = `<span class="portail-sort-word">sort</span>`
        + `<select class="portail-sort-key" title="what the list is sorted by"${now.order === "random" ? " disabled" : ""}>`
        + keys.map((k) => `<option value="${esc(k.key)}"${k.key === shown ? " selected" : ""}>${esc(k.label)}</option>`).join("")
        + `</select>`
        + ORDERS.map(([order, glyph, title]) => (
          `<button type="button" class="portail-sort-order${order === now.order ? " lit" : ""}" data-order="${order}"`
          + ` title="${esc(title)}">${glyph}</button>`)).join("");
    }

    async function apply(sort) {
      await options.apply(Portail.sortText(sort));
      draw();
    }

    // Set, never added: a control made again on the same element answers each pick once.
    element.onchange = async (e) => {
      if (!e.target.closest(".portail-sort-key")) return;
      shown = e.target.value;
      await apply({ key: shown, order: Portail.sortOf(options.sort()).order === "down" ? "down" : "up" });
    };

    element.onclick = async (e) => {
      const button = e.target.closest(".portail-sort-order");
      if (!button) return;
      const order = button.dataset.order;
      const now = Portail.sortOf(options.sort());
      if (order === "random") {
        let seed;
        do seed = String(Math.floor(Math.random() * 1e9)); while (seed === now.seed);
        await apply({ order, seed });
      } else if (order !== now.order) {
        await apply({ key: shown, order });
      }
    };

    draw();
    return { draw };
  };
})();
