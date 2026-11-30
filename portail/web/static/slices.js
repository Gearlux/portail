// Slices — named filters — as a row of chips beside a page's filter. An app keeps its slices in its workspace file,
// `{name: filter text}`, each filter checked by `portail.query.checked_slices` when it is saved.
//
// A page loads this script after `portail/shell.js` and hands the row its own filter and its own save:
//
//   const row = Portail.slices(element, {
//     slices: () => ({ val: "split = val" }),   // the workspace's slices, read each time the row is drawn
//     filter: () => "split = val",              // the filter the page has applied now
//     apply: (text) => …,                       // apply this filter the page's own way ("" clears it)
//     save: async (slices) => …,                // keep the whole map; a refusal throws its words
//     ask: async (question, suggested) => …,    // optional: a name, or null for no answer (default window.prompt)
//   });
//   row.draw();                                 // again whenever the page's filter or slices change
//
// A chip applies its slice and is lit while the filter applied is its own; a click on the lit chip clears the filter.
// `+ slice` keeps the filter applied under a name asked for. A right-click renames a chip in its place; an empty
// name deletes it. A name another slice has is refused.
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  const esc = (text) => Portail.escape(text);
  const same = (a, b) => String(a || "").trim() === String(b || "").trim();

  Portail.slices = (element, options) => {
    const ask = options.ask || (async (question, suggested) => window.prompt(question, suggested));
    const slices = () => options.slices() || {};
    const applied = () => String(options.filter() || "");

    function draw() {
      element.classList.add("portail-slices");
      const now = applied();
      const chips = Object.entries(slices()).map(([name, text]) => (
        `<button type="button" class="portail-slice${same(text, now) ? " lit" : ""}" data-slice="${esc(name)}"`
        + ` title="${esc(text)}">${esc(name)}</button>`));
      const add = `<button type="button" class="portail-slice-add"${now.trim() ? "" : " disabled"}`
        + ` title="keep the filter applied now under a name">+ slice</button>`;
      element.innerHTML = chips.join("") + add;
    }

    async function keep(next) {
      try { await options.save(next); } catch (e) { Portail.toast(e.message, true); }
      draw();
    }

    function taken(name, except = null) {
      if (name === except || !(name in slices())) return false;
      Portail.toast(`a slice named '${name}' is there already`, true);
      return true;
    }

    // Set, never added: a row made again on the same element answers each click once.
    element.onclick = async (e) => {
      const chip = e.target.closest(".portail-slice");
      if (chip) {
        const text = slices()[chip.dataset.slice];
        await options.apply(same(text, applied()) ? "" : text);
        draw();
        return;
      }
      if (!e.target.closest(".portail-slice-add")) return;
      const text = applied().trim();
      if (!text) return;
      const name = String((await ask(`a name for the slice '${text}'`, "")) || "").trim();
      if (!name || taken(name)) return;
      await keep({ ...slices(), [name]: text });
    };

    element.oncontextmenu = async (e) => {
      const chip = e.target.closest(".portail-slice");
      if (!chip) return;
      e.preventDefault();
      const old = chip.dataset.slice;
      const answer = await ask(`rename the slice '${old}' — an empty name deletes it`, old);
      if (answer === null || answer === undefined) return;
      const name = String(answer).trim();
      if (name === old || taken(name, old)) return;
      const next = {};
      for (const [key, text] of Object.entries(slices())) {
        if (key !== old) next[key] = text;
        else if (name) next[name] = text;
      }
      await keep(next);
    };

    draw();
    return { draw };
  };
})();
