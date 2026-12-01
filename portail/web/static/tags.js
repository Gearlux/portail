// Tags — words kept beside the data for a record, a part of one or a dataset. Two pieces a page hands its own tags
// and its own filter:
//
//   const row = Portail.tagRow(element, {
//     tags: () => ["suspect"],                  // the thing's tags, read each time the row is drawn
//     offered: () => [{ tag: "hard", count: 12 }, …],   // the tags in use, offered while typing (most used first)
//     add: async (word) => …,                   // give the thing the word; a refusal throws its words
//     remove: async (word) => …,                // take it away; a refusal throws its words
//   });
//   row.draw();   row.focus();                  // focus(): the cursor in + tag
//
//   const menu = Portail.tagMenu(button, {
//     offered: () => [{ tag, count }],          // read each time the menu opens
//     filter: () => "tags has suspect",         // the filter applied now
//     apply: (text) => …,                       // apply this filter the page's own way
//     key: "tags",                              // optional: the entry the terms test
//   });
//   menu.draw();                                // again whenever the filter changes: lit while it holds a tag term
//
// The menu writes into the filter, never beside it: a `+` writes `tags has <word>` (several: `tags has a, b`, ANY of
// them), a `−` writes `tags != <word>` (the thing lacks it), a click on a lit sign takes the word out again, and every
// other term is left as it is. `Portail.tagTerms(filter, word, how, key)` is that one rule.
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  const esc = (text) => Portail.escape(text);

  // The filter's terms: joined by `and`, an `and` inside quotes being part of its term.
  function termsOf(text) {
    const terms = [];
    let start = 0;
    let quote = null;
    const source = String(text || "");
    for (let i = 0; i < source.length; i += 1) {
      const c = source[i];
      if (quote) {
        if (c === quote) quote = null;
      } else if (c === '"' || c === "'") {
        quote = c;
      } else if (/\s/.test(c) && /^\s+and\s+/i.test(source.slice(i))) {
        terms.push(source.slice(start, i).trim());
        i += source.slice(i).match(/^\s+and\s+/i)[0].length - 1;
        start = i + 1;
      }
    }
    terms.push(source.slice(start).trim());
    return terms.filter(Boolean);
  }

  const words = (list) => list.split(",").map((w) => w.trim().replace(/^["']|["']$/g, "")).filter(Boolean);
  const hasOf = (term, key) => {
    const found = term.match(new RegExp(`^${key}\\s+has\\s+(.+)$`, "i"));
    return found ? words(found[1]) : null;
  };
  const notOf = (term, key) => {
    const found = term.match(new RegExp(`^${key}\\s*!=\\s*(\\S+)$`, "i"));
    return found ? found[1].replace(/^["']|["']$/g, "") : null;
  };

  // What the filter says of each word: `has` (a `+` is lit), `not` (a `−` is lit).
  function stated(text, key) {
    const has = new Set();
    const not = new Set();
    for (const term of termsOf(text)) {
      (hasOf(term, key) || []).forEach((w) => has.add(w));
      const lacking = notOf(term, key);
      if (lacking) not.add(lacking);
    }
    return { has, not };
  }

  Portail.tagTerms = (text, word, how, key = "tags") => {
    const now = stated(text, key);
    const has = [...now.has].filter((w) => w !== word);
    const not = [...now.not].filter((w) => w !== word);
    if (how === "has" && !now.has.has(word)) has.push(word);
    if (how === "not" && !now.not.has(word)) not.push(word);
    const ours = [...(has.length ? [`${key} has ${has.join(", ")}`] : []), ...not.map((w) => `${key} != ${w}`)];
    // The tag terms take the place the first of them had; written for the first time, they go last.
    const placed = [];
    let wrote = false;
    for (const term of termsOf(text)) {
      if (hasOf(term, key) === null && notOf(term, key) === null) placed.push(term);
      else if (!wrote) { placed.push(...ours); wrote = true; }
    }
    if (!wrote) placed.push(...ours);
    return placed.join(" and ");
  };

  Portail.tagMenu = (button, options) => {
    const key = options.key || "tags";
    let menu = null;

    function draw() {
      const now = stated(options.filter(), key);
      button.classList.toggle("lit", now.has.size > 0 || now.not.size > 0);
      if (!menu) return;
      const offered = options.offered() || [];
      menu.innerHTML = offered.length
        ? offered.map(({ tag, count }) => (
          `<div class="portail-tag-line" data-tag="${esc(tag)}">`
          + `<button type="button" data-how="not" class="${now.not.has(tag) ? "lit" : ""}" title="lacking ${esc(tag)}">−</button>`
          + `<span class="portail-tag-word">${esc(tag)}</span><span class="portail-tag-count">${esc(count)}</span>`
          + `<button type="button" data-how="has" class="${now.has.has(tag) ? "lit" : ""}" title="having ${esc(tag)}">+</button>`
          + "</div>")).join("")
        : '<div class="portail-tag-none">no tags yet</div>';
    }

    function close() {
      if (menu) menu.remove();
      menu = null;
      document.removeEventListener("mousedown", outside, true);
      document.removeEventListener("keydown", escape, true);
    }
    function outside(e) { if (menu && !menu.contains(e.target) && e.target !== button) close(); }
    function escape(e) { if (e.key === "Escape") { e.stopPropagation(); close(); } }

    function open() {
      menu = document.createElement("div");
      menu.className = "portail-tag-menu";
      const box = button.getBoundingClientRect();
      menu.style.left = `${box.left + window.scrollX}px`;
      menu.style.top = `${box.bottom + window.scrollY + 2}px`;
      document.body.appendChild(menu);
      menu.onclick = async (e) => {
        const line = e.target.closest(".portail-tag-line");
        if (!line) return;
        const sign = e.target.closest("[data-how]");
        const how = sign ? sign.dataset.how : "has";
        await options.apply(Portail.tagTerms(options.filter(), line.dataset.tag, how, key));
        draw();
      };
      document.addEventListener("mousedown", outside, true);
      document.addEventListener("keydown", escape, true);
      draw();
    }

    // Set, never added: a menu made again on the same button answers each click once, and closes the one open.
    if (button.portailTagMenu) button.portailTagMenu.close();
    button.onclick = () => (menu ? close() : open());
    button.portailTagMenu = { draw, close };
    return button.portailTagMenu;
  };

  Portail.tagRow = (element, options) => {
    let chosen = -1;
    let typed = "";

    function offers() {
      const own = new Set(options.tags() || []);
      const text = typed.trim().toLowerCase();
      return (options.offered() || [])
        .filter(({ tag }) => !own.has(tag) && (!text || tag.includes(text)))
        .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag));
    }

    function drawOffers(input) {
      const list = element.querySelector(".portail-tag-offers");
      if (!list) return;
      const shown = document.activeElement === input ? offers() : [];
      if (chosen >= shown.length) chosen = shown.length - 1;
      list.innerHTML = shown.map(({ tag, count }, i) => (
        `<div class="portail-tag-offer${i === chosen ? " lit" : ""}" data-tag="${esc(tag)}">`
        + `<span>${esc(tag)}</span><span class="portail-tag-count">${esc(count)}</span></div>`)).join("");
      list.classList.toggle("open", shown.length > 0);
    }

    function draw() {
      element.classList.add("portail-tags");
      const chips = (options.tags() || []).map((tag) => (
        `<span class="portail-tag" data-tag="${esc(tag)}">${esc(tag)}`
        + `<button type="button" class="portail-tag-x" title="take ${esc(tag)} away" aria-label="remove ${esc(tag)}">×</button></span>`));
      element.innerHTML = chips.join("")
        + `<span class="portail-tag-field"><input class="portail-tag-add" spellcheck="false" placeholder="+ tag" value="${esc(typed)}">`
        + '<div class="portail-tag-offers"></div></span>';
      const input = element.querySelector(".portail-tag-add");
      input.oninput = () => { typed = input.value; chosen = -1; drawOffers(input); };
      input.onfocus = () => drawOffers(input);
      input.onblur = () => setTimeout(() => drawOffers(input), 150);
      input.onkeydown = async (e) => {
        const shown = offers();
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          e.stopPropagation();
          chosen = Math.max(-1, Math.min(shown.length - 1, chosen + (e.key === "ArrowDown" ? 1 : -1)));
          drawOffers(input);
        } else if (e.key === "Enter") {
          e.preventDefault();
          e.stopPropagation();
          const word = chosen >= 0 && shown[chosen] ? shown[chosen].tag : input.value.trim();
          if (word) await add(word);
        } else if (e.key === "Escape") {
          e.stopPropagation();
          input.blur();
        } else {
          e.stopPropagation();  // a letter typed here is the word's, never the page's own key
        }
      };
    }

    async function add(word) {
      try {
        await options.add(word);
      } catch (e) {
        Portail.toast(e.message, true);
        return;
      }
      typed = "";
      chosen = -1;
      draw();
      focus();
    }

    function focus() {
      const input = element.querySelector(".portail-tag-add");
      if (!input) return;
      input.focus();
      drawOffers(input);
    }

    // Set, never added: a row made again on the same element answers each click once.
    element.onclick = async (e) => {
      const cross = e.target.closest(".portail-tag-x");
      if (cross) {
        try { await options.remove(cross.closest(".portail-tag").dataset.tag); } catch (err) { Portail.toast(err.message, true); }
        draw();
        return;
      }
      const offer = e.target.closest(".portail-tag-offer");
      if (offer) await add(offer.dataset.tag);
    };
    element.onmousedown = (e) => { if (e.target.closest(".portail-tag-offer")) e.preventDefault(); };

    return { draw, focus };
  };
})();
