// A payload drawn from its JSON form: a table, lines over one axis (a series) or named points (a scatter).
//
// A page loads this script after `portail/shell.js` and hands it what a server answered:
//
//   element.innerHTML = Portail.drawPayload(answer, {
//     colour: (label, classes, value) => "#3987e5",   // optional: a point's colour by the value it is coloured by
//     shared: Portail.sharedByScatters([one, other]), // optional: scatters drawn side by side, over the same axes
//   });
//
// The form says what it is under `payload` — "table", "series" or "scatter" — and the drawing follows that word,
// never the shapes of the arrays: a series of falling numbers is still lines, four points are still points. A list's
// `null` is a value nobody has; it is drawn as a gap (a line) or left out (a point), and written as "–" (a cell).
// An answer carrying `error` instead is drawn as its words.
//
//   table   {columns: [{name, values}], matrix: null}                  a column per name, a row per place
//           {columns: [], matrix: {rows: {title, labels}, columns: {title, labels}, values: [[…]]}}
//                                                                     with `rows: {key, order}` among the options,
//                                                                     its rows in `order`, to be dragged (dragRows)
//   series  {x: {label, unit, values, step}, y: {label, unit}, lines: [{name, values}]}
//                                                                     `step`: each x is the start of a bin
//   scatter {x: {label, unit, values}, y: {…}, ids: […], value: {label, values, classes} | null,
//            lines: [{name, x: […], y: […]}], bands: [{low, high, label}]}
//                                                                     both optional: lines over the points, stretches
//                                                                     of x shaded behind them, each named over it
//
// A scatter's points are drawn in their order, the last on top. Its colours go to the names in `value.classes`
// (optional) in that order, then to any other in the order the points and lines first name it — so points put in
// another order to change which lie on top keep their colours.
//
// A series or a scatter is drawn as a chart with both axes: the y axis' name and unit over the plot and its ticks at
// its left, the x axis' ticks and its name and unit under it, a grid line through every tick, and the names of the
// lines or classes in a row of their own. A tick is a round value (a step of 1, 2 or 5 times a power of ten); a large
// or small step is counted in its SI prefix, put on the unit (frequency (MHz): 1930, 1935) or, for an axis with no
// unit or a dB unit, after each value (10µ).
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  // Eight hues in a fixed order, then grey for every value past them.
  const PALETTE = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];
  const OTHER = "#8b8b8b";
  const [W, H, PAD] = [300, 150, 8];

  const esc = (text) => Portail.escape(text);
  const shown = (v) => (v == null ? "–" : typeof v === "number" && !Number.isInteger(v) ? v.toPrecision(4) : String(v));
  const finite = (v) => typeof v === "number" && Number.isFinite(v);

  // Round values over [low, high]: about `count` of them, each step 1, 2 or 5 times a power of ten.
  function roundValues(low, high, count = 4) {
    const rough = (high - low) / count;
    if (!(rough > 0) || !Number.isFinite(rough)) return { values: [], step: 1 };
    const magnitude = 10 ** Math.floor(Math.log10(rough));
    const residual = rough / magnitude;
    const step = (residual < 1.5 ? 1 : residual < 3 ? 2 : residual < 7 ? 5 : 10) * magnitude;
    const values = [];
    for (let k = Math.ceil(low / step - 1e-9); k * step <= high + step * 1e-9; k += 1) values.push(k * step);
    return { values, step };
  }

  // How an axis whose ticks are `step` apart writes them: the power of a thousand the step is counted in (none from a
  // hundredth to a thousand), its prefix on the unit — or after each value for an axis with no unit or a dB unit —
  // and as many decimals as the step needs. `name` is the axis' name with that unit.
  const PREFIXES = { 12: "T", 9: "G", 6: "M", 3: "k", 0: "", "-3": "m", "-6": "µ", "-9": "n", "-12": "p" };
  function counted(axis, step) {
    const power = step >= 1e-2 && step < 1e3 ? 0 : Math.max(-12, Math.min(12, 3 * Math.floor(Math.log10(step) / 3)));
    const prefix = PREFIXES[power];
    const decimals = Math.max(0, -Math.floor(Math.log10(step / 10 ** power) + 1e-9));
    const onUnit = !!axis.unit && !/^dB/.test(axis.unit);
    const write = (v) => {
      const text = (v / 10 ** power).toFixed(decimals);
      if (Number(text) === 0) return (0).toFixed(decimals);  // never "-0"
      return onUnit ? text : `${text}${prefix}`;
    };
    return { write, name: axis.unit ? `${axis.label} (${onUnit ? prefix : ""}${axis.unit})` : axis.label || "" };
  }

  // A side of a plot — `{axis, low, width, pad, size, count}`: the stretch of values it spans, drawn over `size` with
  // `pad` left free at both ends, in about `count` ticks — as its ticks `[[text, %], …]` (each at its % of the side,
  // from the left or the bottom) and its name. The x side takes about 3: its values stand side by side, and a plot
  // drawn 180 px wide has room for no more.
  function sideOf(side) {
    const { values, step } = roundValues(side.low, side.low + side.width, side.count);
    const { write, name } = counted(side.axis || {}, step);
    const along = (v) => (100 * (side.pad + ((side.size - 2 * side.pad) * (v - side.low)) / side.width)) / side.size;
    return { ticks: values.map((v) => [write(v), along(v)]), name };
  }

  // [low, width] of the finite values, a width of 1 where they are all one value
  function span(values) {
    const numbers = values.filter(finite);
    if (!numbers.length) return [0, 1];
    const low = Math.min(...numbers);
    return [low, Math.max(...numbers) - low || 1];
  }

  function defaultColour(label, classes, value) {
    const index = classes.indexOf(value);
    return index >= 0 && index < PALETTE.length ? PALETTE[index] : OTHER;
  }

  // The places of `names` in `order`: the names it lists first, in its order, then every other as they come — a name
  // twice takes its places in turn.
  const inOrder = (names, order) => {
    const rank = new Map((order || []).map((name, i) => [String(name), i]));
    const at = (i) => (rank.has(String(names[i])) ? rank.get(String(names[i])) : rank.size);
    return names.map((_, i) => i).sort((a, b) => at(a) - at(b) || a - b);
  };
  Portail.rowsInOrder = inOrder;
  const sameNames = (a, b) => a.length === b.length && new Set(a.map(String)).size === new Set([...a, ...b].map(String)).size;

  // A matrix's ends (`m.ends`: {better: "higher" | "lower", best, worst}, the two words optional): each number cell
  // tinted blue (better) → red (worse); the highest and the lowest cell marked ▲ ▼, their row and column lit, and named
  // in a line under the table; in each row, its best cell underlined and its worst underlined dotted. A square matrix
  // (its columns name its rows) leaves its diagonal out — a row against itself. Ends that are alike mark nothing.
  function matrixEnds(m, square) {
    const higher = m.ends.better !== "lower";
    const [bestWord, worstWord] = [m.ends.best || "best", m.ends.worst || "worst"];
    const counted = (i, j) => finite(m.values[i][j]) && !(square && m.rows.labels[i] === m.columns.labels[j]);
    const cells = [];
    m.values.forEach((row, i) => row.forEach((v, j) => { if (counted(i, j)) cells.push({ i, j, v }); }));
    const numbers = m.values.flat().filter(finite);
    const [low, high] = [Math.min(...numbers), Math.max(...numbers)];
    let top = null;
    let bottom = null;
    for (const c of cells) {
      if (!top || c.v > top.v) top = c;
      if (!bottom || c.v < bottom.v) bottom = c;
    }
    if (!top || top.v === bottom.v) top = bottom = null;
    const inRow = m.values.map((row, i) => {
      const there = cells.filter((c) => c.i === i);
      const most = there.reduce((a, c) => (!a || c.v > a.v ? c : a), null);
      const least = there.reduce((a, c) => (!a || c.v < a.v ? c : a), null);
      if (!most || most.v === least.v) return {};
      return higher ? { best: most.j, worst: least.j } : { best: least.j, worst: most.j };
    });
    const tint = (v) => {
      let t = high > low ? (v - low) / (high - low) : 0.5;
      if (higher) t = 1 - t;
      return `rgba(${Math.round(79 + t * 165)}, ${Math.round(193 - t * 58)}, ${Math.round(255 - t * 142)}, 0.35)`;
    };
    const is = (end, i, j) => end && end.i === i && end.j === j;
    const marked = (axis, k) => [top, bottom].some((end) => end && end[axis === "row" ? "i" : "j"] === k);
    const cell = (i, j) => {
      const v = m.values[i][j];
      const end = is(top, i, j) ? "highest" : is(bottom, i, j) ? "lowest" : "";
      const side = inRow[i].best === j ? "best" : inRow[i].worst === j ? "worst" : "";
      const style = finite(v) ? ` style="background:${tint(v)}"` : "";
      const said = [end && `the ${end}`, side && `the ${side === "best" ? bestWord : worstWord} in its row`].filter(Boolean).join(" — ");
      const sign = end ? `<span class="portail-end-sign">${end === "highest" ? "▲" : "▼"}</span>` : "";
      return `<td${style}${end ? ` data-end="${end}"` : ""}${side ? ` data-row-end="${side}"` : ""}${said ? ` title="${esc(said)}"` : ""}>${sign}${esc(shown(v))}</td>`;
    };
    const named = (end, word) => (end ? `<span>${word} ${esc(m.rows.labels[end.i])} → ${esc(m.columns.labels[end.j])}: ${esc(shown(end.v))}</span>` : "");
    const lines = [named(top, "▲ highest"), named(bottom, "▼ lowest")];
    if (inRow.some((one) => one.best != null)) {
      lines.push(`<span class="portail-muted">in each row: <span class="portail-row-best">${esc(bestWord)}</span> underlined, <span class="portail-row-worst">${esc(worstWord)}</span> dotted</span>`);
    }
    const text = lines.filter(Boolean).join("");
    return { marked, cell, lines: text ? `<p class="portail-matrix-ends">${text}</p>` : "" };
  }

  // `rows` ({key, order}, optional): the rows drawn in `order` and each marked to be dragged (`Portail.dragRows`) — a
  // matrix whose columns name its rows takes its columns in the same order, so the diagonal stays the diagonal.
  function table(p, rows) {
    const marked = (name) => (rows ? ` data-row="${esc(String(name))}" draggable="true" title="drag to move this row"` : "");
    const open = `<table class="portail-payload-table"${rows ? ` data-row-order="${esc(rows.key)}"` : ""}>`;
    if (p.matrix) {
      const m = p.matrix;
      const square = sameNames(m.rows.labels, m.columns.labels);
      const order = inOrder(m.rows.labels, rows ? rows.order : []);
      const across = inOrder(m.columns.labels, rows && square ? rows.order : []);
      const e = m.ends ? matrixEnds(m, square) : null;
      const lit = (axis, k) => (e && e.marked(axis, k) ? ' class="portail-end-marked"' : "");
      const head = `<tr><th>${esc(m.rows.title)}</th>${across.map((j) => `<th${lit("column", j)}>${esc(m.columns.labels[j])}</th>`).join("")}</tr>`;
      const body = order.map((i) => `<tr${marked(m.rows.labels[i])}><th class="name${e && e.marked("row", i) ? " portail-end-marked" : ""}">${esc(m.rows.labels[i])}</th>`
        + `${across.map((j) => (e ? e.cell(i, j) : `<td>${esc(shown(m.values[i][j]))}</td>`)).join("")}</tr>`);
      return `${open}${head}${body.join("")}</table>${e ? e.lines : ""}`;
    }
    const names = p.columns.length ? p.columns[0].values : [];
    const head = `<tr>${p.columns.map((c) => `<th>${esc(c.name)}</th>`).join("")}</tr>`;
    const body = inOrder(names, rows ? rows.order : []).map((i) => `<tr${marked(names[i])}>${p.columns.map((c, j) => (
      `<td${j ? "" : ' class="name"'}>${esc(shown(c.values[i]))}</td>`)).join("")}</tr>`);
    return `${open}${head}${body.join("")}</table>`;
  }

  // A table's rows dragged into another order, in every table under `root` marked for it — `data-row-order="<key>"` on
  // the table, `data-row="<name>"` and `draggable="true"` on each row that moves, as `drawPayload` marks a table drawn
  // with `rows`. A row let go over another goes above or below it, by the half it is let go in, and `save(key, names)`
  // is called with the table's row names in their new order; the page draws the table again in it. Wired once per
  // root.
  Portail.dragRows = (root, save) => {
    let dragged = null;
    const rowAt = (e) => {
      const row = e.target.closest ? e.target.closest("tr[data-row]") : null;
      return row && row.closest("table[data-row-order]") ? row : null;
    };
    const over = (e) => {
      const row = rowAt(e);
      return row && dragged && row !== dragged && row.closest("table") === dragged.closest("table") ? row : null;
    };
    const below = (e, row) => { const box = row.getBoundingClientRect(); return e.clientY > box.top + box.height / 2; };
    const unmark = () => root.querySelectorAll(".portail-row-above, .portail-row-below")
      .forEach((row) => row.classList.remove("portail-row-above", "portail-row-below"));
    root.addEventListener("dragstart", (e) => {
      const row = rowAt(e);
      if (!row) return;
      dragged = row;
      row.classList.add("portail-row-dragged");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", row.dataset.row);
    });
    root.addEventListener("dragover", (e) => {
      const row = over(e);
      unmark();
      if (!row) return;
      e.preventDefault();
      row.classList.add(below(e, row) ? "portail-row-below" : "portail-row-above");
    });
    root.addEventListener("dragend", () => {
      unmark();
      if (dragged) dragged.classList.remove("portail-row-dragged");
      dragged = null;
    });
    root.addEventListener("drop", (e) => {
      const row = over(e);
      if (!row) return;
      e.preventDefault();
      const table = row.closest("table");
      const rows = [...table.rows].filter((one) => one.dataset.row != null && one !== dragged);
      rows.splice(rows.indexOf(row) + (below(e, row) ? 1 : 0), 0, dragged);
      unmark();
      dragged.classList.remove("portail-row-dragged");
      dragged = null;
      save(table.dataset.rowOrder, [...new Set(rows.map((one) => one.dataset.row))]);
    });
  };

  // The grid lines through the ticks of a W x H plot: a level line per y tick, an upright one per x tick.
  function grid(x, y) {
    const level = y.ticks.map(([, at]) => (H * (100 - at)) / 100)
      .map((h) => `<line class="portail-payload-grid h" x1="${PAD}" x2="${W - PAD}" y1="${h.toFixed(2)}" y2="${h.toFixed(2)}"></line>`);
    const upright = x.ticks.map(([, at]) => (W * at) / 100)
      .map((w) => `<line class="portail-payload-grid v" x1="${w.toFixed(2)}" x2="${w.toFixed(2)}" y1="${PAD}" y2="${H - PAD}"></line>`);
    return level.join("") + upright.join("");
  }

  // A plot as a chart (user report 2026-12-01: "I want axis"): the y axis' name over it (none for an axis with no
  // name), its ticks at its left, the x axis' ticks and name under it, then the legend.
  function chart(x, y, plot, keys) {
    const title = y.name ? `<div class="portail-payload-ytitle">${esc(y.name)}</div>` : "";
    const wide = Math.max(1, ...y.ticks.map(([text]) => text.length));
    const left = y.ticks.map(([text, at]) => `<span style="top:${(100 - at).toFixed(2)}%">${esc(text)}</span>`).join("");
    const under = x.ticks.map(([text, at]) => `<span style="left:${at.toFixed(2)}%">${esc(text)}</span>`).join("");
    return `<div class="portail-payload-chart">${title}`
      + `<div class="portail-payload-yticks" style="width:calc(${wide}ch + 2px)">${left}</div>${plot}`
      + `<div class="portail-payload-xticks">${under}</div><div class="portail-payload-xtitle">${esc(x.name)}</div>`
      + `${legend(keys)}</div>`;
  }

  // The names of the lines or classes, a dot of each one's colour before it: "" for none.
  function legend(keys) {
    return keys.length ? `<div class="portail-payload-legend">${keys.map(([name, colour]) => (
      `<span class="portail-payload-key"><span class="dot" style="background:${colour}"></span>${esc(name)}</span>`)).join("")}</div>` : "";
  }

  // One line of bins: a bar per bin, as tall as its value is of the highest.
  function bars(p) {
    const line = p.lines[0];
    const top = Math.max(...line.values.filter(finite), 0) || 1;
    const xs = p.x.values;
    const cells = line.values.map((v, k) => `<span style="height:${(100 * (finite(v) ? v : 0)) / top}%" `
      + `title="${esc(`${shown(xs[k])}…${shown(xs[k] + p.x.step)}: ${shown(v)} ${line.name}`)}"></span>`).join("");
    const first = xs.length ? xs[0] : 0;
    const x = sideOf({ count: 3, axis: p.x, low: first, width: xs.length ? xs[xs.length - 1] + p.x.step - first : 1, pad: 0, size: 1 });
    const y = sideOf({ axis: p.y, low: 0, width: top, pad: 0, size: 1 });
    return chart(x, y, `<div class="portail-payload-bars">${cells}</div>`, []);
  }

  // Lines over one axis: a polyline per line, broken where a value is missing.
  function lines(p, colour) {
    const xs = p.x.values;
    const [x0, xw] = span(xs);
    const [y0, yh] = span(p.lines.flatMap((line) => line.values));
    const at = (x, y) => `${(PAD + ((W - 2 * PAD) * (x - x0)) / xw).toFixed(2)},${(H - PAD - ((H - 2 * PAD) * (y - y0)) / yh).toFixed(2)}`;
    const names = p.lines.map((line) => line.name);
    const paths = p.lines.map((line) => {
      const runs = [[]];
      line.values.forEach((y, k) => {
        if (finite(y) && finite(xs[k])) runs[runs.length - 1].push(at(xs[k], y));
        else if (runs[runs.length - 1].length) runs.push([]);
      });
      const stroke = colour("", names, line.name);
      return runs.filter((run) => run.length).map((run) => (run.length === 1
        ? `<circle cx="${run[0].split(",")[0]}" cy="${run[0].split(",")[1]}" r="2" fill="${stroke}"></circle>`
        : `<polyline points="${run.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.5"><title>${esc(line.name)}</title></polyline>`)).join("");
    }).join("");
    const keys = p.lines.length > 1 ? names.map((n) => [n, colour("", names, n)]) : [];
    const x = sideOf({ count: 3, axis: p.x, low: x0, width: xw, pad: PAD, size: W });
    const y = sideOf({ axis: p.y, low: y0, width: yh, pad: PAD, size: H });
    return chart(x, y, `<svg class="portail-payload-lines" viewBox="0 0 ${W} ${H}" role="img">${grid(x, y)}${paths}</svg>`, keys);
  }

  // Every x and every y a scatter draws: its points, its lines and the ends of its bands.
  const xsOf = (p) => [p.x.values, ...(p.lines || []).map((line) => line.x), (p.bands || []).flatMap((band) => [band.low, band.high])].flat();
  const ysOf = (p) => [p.y.values, ...(p.lines || []).map((line) => line.y)].flat();
  const pointClasses = (p) => (p.value ? p.value.values.map((v) => String(v)) : []);
  // the names a scatter's colours are given to, in their order: its `value.classes` first, then its points' and lines'
  const colourClasses = (p) => [...(p.value && p.value.classes ? p.value.classes.map((v) => String(v)) : []), ...pointClasses(p)];

  // What scatters drawn side by side share, so one can be read against the other: the stretch of each axis that holds
  // them all, and the names the colours are given to, the points' first — a name has one colour in all of them.
  Portail.sharedByScatters = (plots) => ({
    x: span(plots.flatMap(xsOf)),
    y: span(plots.flatMap(ysOf)),
    classes: [...new Set([...plots.flatMap(colourClasses), ...plots.flatMap((p) => (p.lines || []).map((line) => line.name))])],
  });

  function scatter(p, given, shared) {
    const over = p.lines || [];
    const bands = p.bands || [];
    const [x0, xw] = shared ? shared.x : span(xsOf(p));
    const [y0, yh] = shared ? shared.y : span(ysOf(p));
    const colour = shared ? (label, _own, value) => given(label, shared.classes, value) : given;
    const across = (v) => PAD + ((W - 2 * PAD) * (v - x0)) / xw;
    const up = (v) => H - PAD - ((H - 2 * PAD) * (v - y0)) / yh;
    const by = pointClasses(p);
    const classes = [...new Set([...colourClasses(p), ...over.map((line) => line.name)])];
    const fill = (i) => (p.value ? colour(p.value.label, classes, by[i]) : PALETTE[0]);
    const points = p.ids.map((id, i) => {
      const [x, y] = [p.x.values[i], p.y.values[i]];
      if (!finite(x) || !finite(y)) return "";
      const what = `${id}: ${shown(x)} × ${shown(y)}${p.value ? ` · ${by[i]}` : ""}`;
      return `<circle data-id="${esc(id)}" cx="${across(x).toFixed(2)}" `
        + `cy="${up(y).toFixed(2)}" r="3" fill="${fill(i)}"><title>${esc(what)}</title></circle>`;
    }).join("");
    const label = p.value ? p.value.label : "";
    const shaded = bands.map((band) => `<rect class="portail-payload-band" x="${across(band.low).toFixed(2)}" y="${PAD}" `
      + `width="${(across(band.high) - across(band.low)).toFixed(2)}" height="${H - 2 * PAD}"><title>${esc(`${band.label}: ${
        shown(band.low)}…${shown(band.high)}`)}</title></rect>`).join("");
    const strokes = over.map((line) => {
      const runs = [[]];
      line.x.forEach((v, k) => {
        if (finite(v) && finite(line.y[k])) runs[runs.length - 1].push(`${across(v).toFixed(2)},${up(line.y[k]).toFixed(2)}`);
        else if (runs[runs.length - 1].length) runs.push([]);
      });
      return runs.filter((run) => run.length > 1).map((run) => `<polyline points="${run.join(" ")}" fill="none" `
        + `stroke="${colour(label, classes, line.name)}" stroke-width="1.5"><title>${esc(line.name)}</title></polyline>`).join("");
    }).join("");
    const keys = classes.map((c) => [c, colour(label, classes, c)]);
    const named = [...new Set(bands.map((band) => band.label))].filter(Boolean);
    const x = sideOf({ count: 3, axis: p.x, low: x0, width: xw, pad: PAD, size: W });
    const y = sideOf({ axis: p.y, low: y0, width: yh, pad: PAD, size: H });
    return chart(x, y, `<svg class="portail-payload-points" viewBox="0 0 ${W} ${H}" role="img">${shaded}${grid(x, y)}${points}${strokes}</svg>`,
      [...keys, ...named.map((name) => [name, "var(--portail-band)"])]);
  }

  Portail.drawPayload = (p, options = {}) => {
    if (!p || p.error) return `<p class="error">${esc((p && p.error) || "no answer")}</p>`;
    const colour = options.colour || defaultColour;
    if (p.payload === "table") return table(p, options.rows);
    if (p.payload === "series") return p.x.step && p.lines.length === 1 ? bars(p) : lines(p, colour);
    if (p.payload === "scatter") return scatter(p, colour, options.shared);
    return `<p class="error">${esc(String(p.payload))}: a payload this page does not draw</p>`;
  };
})();
