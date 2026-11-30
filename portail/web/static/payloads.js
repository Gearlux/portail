// A payload drawn from its JSON form: a table, lines over one axis (a series) or named points (a scatter).
//
// A page loads this script after `portail/shell.js` and hands it what a server answered:
//
//   element.innerHTML = Portail.drawPayload(answer, {
//     colour: (label, classes, value) => "#3987e5",   // optional: a point's colour by the value it is coloured by
//   });
//
// The form says what it is under `payload` — "table", "series" or "scatter" — and the drawing follows that word,
// never the shapes of the arrays: a series of falling numbers is still lines, four points are still points. A list's
// `null` is a value nobody has; it is drawn as a gap (a line) or left out (a point), and written as "–" (a cell).
// An answer carrying `error` instead is drawn as its words.
//
//   table   {columns: [{name, values}], matrix: null}                  a column per name, a row per place
//           {columns: [], matrix: {rows: {title, labels}, columns: {title, labels}, values: [[…]]}}
//   series  {x: {label, unit, values, step}, lines: [{name, values}]}  `step`: each x is the start of a bin
//   scatter {x: {label, unit, values}, y: {…}, ids: […], value: {label, values} | null}
"use strict";

(() => {
  const Portail = window.Portail || (window.Portail = {});
  // Eight hues in a fixed order, then grey for every value past them.
  const PALETTE = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];
  const OTHER = "#8b8b8b";
  const [W, H, PAD] = [300, 150, 8];

  const esc = (text) => Portail.escape(text);
  const shown = (v) => (v == null ? "–" : typeof v === "number" && !Number.isInteger(v) ? v.toPrecision(4) : String(v));
  const named = (axis) => (axis.unit ? `${axis.label} (${axis.unit})` : axis.label || "");
  const finite = (v) => typeof v === "number" && Number.isFinite(v);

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

  function table(p) {
    if (p.matrix) {
      const m = p.matrix;
      const head = `<tr><th>${esc(m.rows.title)}</th>${m.columns.labels.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
      const rows = m.values.map((row, i) => `<tr><th class="name">${esc(m.rows.labels[i])}</th>`
        + `${row.map((v) => `<td>${esc(shown(v))}</td>`).join("")}</tr>`);
      return `<table class="portail-payload-table">${head}${rows.join("")}</table>`;
    }
    const count = p.columns.length ? p.columns[0].values.length : 0;
    const head = `<tr>${p.columns.map((c) => `<th>${esc(c.name)}</th>`).join("")}</tr>`;
    const rows = Array.from({ length: count }, (_, i) => `<tr>${p.columns.map((c, j) => (
      `<td${j ? "" : ' class="name"'}>${esc(shown(c.values[i]))}</td>`)).join("")}</tr>`);
    return `<table class="portail-payload-table">${head}${rows.join("")}</table>`;
  }

  function axisRow(left, middle, right) {
    return `<div class="portail-payload-axis"><span>${left}</span><span>${middle}</span><span>${right}</span></div>`;
  }

  // One line of bins: a bar per bin, as tall as its value is of the highest.
  function bars(p) {
    const line = p.lines[0];
    const top = Math.max(...line.values.filter(finite), 0) || 1;
    const xs = p.x.values;
    const cells = line.values.map((v, k) => `<span style="height:${(100 * (finite(v) ? v : 0)) / top}%" `
      + `title="${esc(`${shown(xs[k])}…${shown(xs[k] + p.x.step)}: ${shown(v)} ${line.name}`)}"></span>`).join("");
    const end = xs.length ? shown(xs[xs.length - 1] + p.x.step) : "";
    return `<div class="portail-payload-bars">${cells}</div>${axisRow(xs.length ? shown(xs[0]) : "", esc(named(p.x)), end)}`;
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
    const legend = p.lines.length > 1 ? names.map((n) => (
      `<span class="portail-payload-key"><span class="dot" style="background:${colour("", names, n)}"></span>${esc(n)}</span>`)).join("") : "";
    const ends = xs.filter(finite);
    return `<svg class="portail-payload-lines" viewBox="0 0 ${W} ${H}" role="img">${paths}</svg>`
      + axisRow(ends.length ? shown(Math.min(...ends)) : "", `${esc(named(p.x))}${legend ? ` ${legend}` : ""}`,
        ends.length ? shown(Math.max(...ends)) : "");
  }

  function scatter(p, colour) {
    const [x0, xw] = span(p.x.values);
    const [y0, yh] = span(p.y.values);
    const by = p.value ? p.value.values.map((v) => String(v)) : [];
    const classes = [...new Set(by)];
    const fill = (i) => (p.value ? colour(p.value.label, classes, by[i]) : PALETTE[0]);
    const points = p.ids.map((id, i) => {
      const [x, y] = [p.x.values[i], p.y.values[i]];
      if (!finite(x) || !finite(y)) return "";
      const what = `${id}: ${shown(x)} × ${shown(y)}${p.value ? ` · ${by[i]}` : ""}`;
      return `<circle data-id="${esc(id)}" cx="${(PAD + ((W - 2 * PAD) * (x - x0)) / xw).toFixed(2)}" `
        + `cy="${(H - PAD - ((H - 2 * PAD) * (y - y0)) / yh).toFixed(2)}" r="3" fill="${fill(i)}"><title>${esc(what)}</title></circle>`;
    }).join("");
    const legend = classes.map((c) => (
      `<span class="portail-payload-key"><span class="dot" style="background:${colour(p.value.label, classes, c)}"></span>${esc(c)}</span>`)).join("");
    return `<svg class="portail-payload-points" viewBox="0 0 ${W} ${H}" role="img">${points}</svg>`
      + axisRow(`${esc(named(p.x))} →`, legend, `↑ ${esc(named(p.y))}`);
  }

  Portail.drawPayload = (p, options = {}) => {
    if (!p || p.error) return `<p class="error">${esc((p && p.error) || "no answer")}</p>`;
    const colour = options.colour || defaultColour;
    if (p.payload === "table") return table(p);
    if (p.payload === "series") return p.x.step && p.lines.length === 1 ? bars(p) : lines(p, colour);
    if (p.payload === "scatter") return scatter(p, colour);
    return `<p class="error">${esc(String(p.payload))}: a payload this page does not draw</p>`;
  };
})();
