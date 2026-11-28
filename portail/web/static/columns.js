// A table's columns: each dragged wider or narrower by the right edge of its header, and a value too long for its
// column cut with an ellipsis at the end the column picks — a click on the ellipsis moves the cut to the other end.
//
// A list that is no table shares the cut: it writes its values with `Portail.cutText(text, classes)`, keeps the side
// itself (the box's `direction: rtl` cuts on the left) and asks `Portail.onCutEnd(box, clientX, side)` on a click.
//
// A page loads this script after `portail/shell.js`, writes each cell that may be cut with `Portail.cutText(text)`,
// and hands its table over once:
//
//   const columns = Portail.columns(tableElement, {
//     key: (th) => th.dataset.col || "",        // a header cell's column; "" — neither resized nor kept
//     saved: whatItKept,                        // or null: {widths: {column: px}, cuts: {column: "left" | "right"}}
//     save: (state) => …,                       // once per drag let go, per reset and per cut moved
//     cut: (column) => "right",                 // optional: where a column nobody clicked is cut
//     minPx: 32,                                // optional: no drag makes a column narrower
//   });
//   columns.refresh();   // after the header row was drawn again (rows added to the body need nothing)
//   columns.state();     // what `save` was last given
//
// The widths and the cuts are STYLE RULES naming each column by its place, so a row added later has them at once. Only
// the table's own cells follow them: a cell spanning several columns and a table inside a cell keep their own.
// A width the person dragged is `!important`: it wins over whatever the page's own style says of its cells.
// A press on a grip is never the header's own click, and a double-click on it gives the column its own width back.
// A click on an ellipsis is never the row's: it only moves the cut.
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  const SIDES = ["left", "right"];
  const ELLIPSIS_PX = 16;  // this close to the cut end of a cut value, the click is the ellipsis'
  let tables = 0;

  const escape = (text) => String(text).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));

  // A cell's text as one that can be cut at either end: the box cuts, the span keeps the text itself left to right.
  // `classes` — the page's own, beside the cut's.
  Portail.cutText = (text, classes = "") => (
    `<div class="${escape(`portail-cut ${classes}`.trim())}"><span>${escape(text)}</span></div>`
  );

  // Whether a click at `clientX` is on the ellipsis of `box`, cut at `side`: never on a value that fits.
  Portail.onCutEnd = (box, clientX, side) => {
    if (box.scrollWidth <= box.clientWidth) return false;
    const at = box.getBoundingClientRect();
    return (side === "left" ? clientX - at.left : at.right - clientX) < ELLIPSIS_PX;
  };

  // What was kept, reduced to what it may hold: anything else is left out, never an error.
  function kept(saved) {
    const state = { widths: {}, cuts: {} };
    const entries = (part) => (saved && typeof saved[part] === "object" && saved[part] ? Object.entries(saved[part]) : []);
    for (const [name, width] of entries("widths")) {
      if (typeof width === "number" && Number.isFinite(width) && width > 0) state.widths[name] = width;
    }
    for (const [name, side] of entries("cuts")) if (SIDES.includes(side)) state.cuts[name] = side;
    return state;
  }

  Portail.columns = (table, options = {}) => {
    const key = options.key || ((th) => th.dataset.column || "");
    const cutOf = options.cut || (() => "right");
    const minPx = options.minPx || 32;
    const state = kept(options.saved);
    const mark = `${++tables}`;
    table.dataset.portailColumns = mark;
    const style = document.createElement("style");
    document.head.append(style);

    const headers = () => Array.from(table.querySelectorAll(":scope > thead > tr:first-child > th"));
    const side = (name) => state.cuts[name] || cutOf(name);
    const copy = () => ({ widths: { ...state.widths }, cuts: { ...state.cuts } });
    const keep = () => { if (options.save) options.save(copy()); };

    function rules() {
      const own = `table[data-portail-columns="${mark}"]`;
      const out = [];
      let sized = false;
      headers().forEach((th, at) => {
        const name = key(th);
        if (!name) return;
        const cell = `:is(thead, tbody) > tr > :nth-child(${at + 1}):not([colspan])`;
        const width = state.widths[name];
        if (width) {
          sized = true;
          const px = `${width}px !important`;
          out.push(`${own} > ${cell} { box-sizing: border-box; width: ${px}; min-width: ${px}; max-width: ${px}; `
            + "overflow: hidden; text-overflow: ellipsis; }");
        }
        if (side(name) === "left") out.push(`${own} > ${cell} .portail-cut { direction: rtl; text-align: left; }`);
      });
      // A table told to fill its room would hand a narrowed column its room back.
      if (sized) out.push(`${own} { width: auto !important; }`);
      style.textContent = out.join("\n");
    }

    function drag(grip, th, name, down) {
      down.preventDefault();
      const from = th.getBoundingClientRect().width;
      const before = state.widths[name];
      let moved = false;
      grip.setPointerCapture(down.pointerId);
      document.documentElement.classList.add("portail-resizing");
      const move = (e) => {
        if (!moved && Math.abs(e.clientX - down.clientX) < 1) return;
        moved = true;
        state.widths[name] = Math.max(minPx, Math.round(from + e.clientX - down.clientX));
        rules();
      };
      const end = (e) => {
        grip.removeEventListener("pointermove", move);
        grip.removeEventListener("pointerup", end);
        grip.removeEventListener("pointercancel", end);
        document.documentElement.classList.remove("portail-resizing");
        if (moved && state.widths[name] !== before) keep();
      };
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", end);
      grip.addEventListener("pointercancel", end);
    }

    function refresh() {
      for (const th of headers()) {
        const name = key(th);
        if (!name || th.querySelector(":scope > .portail-grip")) continue;
        const grip = document.createElement("span");
        grip.className = "portail-grip";
        grip.title = "drag to resize the column · double-click: its own width";
        grip.addEventListener("pointerdown", (e) => { if (e.button === 0) drag(grip, th, name, e); });
        th.append(grip);
      }
      rules();
    }

    // In the CAPTURE phase, so neither the header's own click (a sort) nor the row's (opening it) hears these.
    table.addEventListener("click", (e) => {
      if (e.target.closest(".portail-grip")) { e.stopPropagation(); return; }
      const box = e.target.closest(".portail-cut");
      if (!box) return;
      const cell = box.closest("td, th");
      if (!cell || cell.closest("table") !== table) return;
      const th = headers()[cell.cellIndex];
      const name = th ? key(th) : "";
      if (!name) return;
      const at = side(name);
      if (!Portail.onCutEnd(box, e.clientX, at)) return;
      e.stopPropagation();
      state.cuts[name] = at === "left" ? "right" : "left";  // the whole column moves, so its rows stay alike
      rules();
      keep();
    }, true);

    table.addEventListener("dblclick", (e) => {
      const grip = e.target.closest(".portail-grip");
      if (!grip) return;
      e.stopPropagation();
      const name = key(grip.parentElement);
      if (!(name in state.widths)) return;
      delete state.widths[name];
      rules();
      keep();
    }, true);

    refresh();
    return { refresh, state: copy };
  };
})();
