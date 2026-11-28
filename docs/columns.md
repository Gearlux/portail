# A table's columns

A list drawn as a table soon holds a value longer than its column: a file's name, a path. `portail/columns.js` lets
the person drag any column wider or narrower, and choose which end of a long value stays on screen.

## Hand over a table

Load the script after the shell's, and write each cell that may be cut with `Portail.cutText`:

```html
<script src="portail/shell.js"></script>
<script src="portail/columns.js"></script>
```

```js
thead.innerHTML = `<tr><th data-column="name">name</th><th data-column="label">label</th></tr>`;
tbody.innerHTML = rows.map((r) => `<tr><td>${Portail.cutText(r.name)}</td><td>${Portail.cutText(r.label)}</td></tr>`).join("");

const columns = Portail.columns(table, {
  key: (th) => th.dataset.column || "",  // optional (this is the default); "" — a column neither resized nor cut
  saved: keptColumns,                    // null on a first visit
  save: (state) => keep(state),          // once per drag let go, per reset and per cut moved
  cut: (column) => (column === "name" ? "left" : "right"),   // optional — the default is "right"
  minPx: 32,                             // optional — no drag makes a column narrower
});
columns.refresh();                       // after the header row was drawn again
```

A header cell must be positioned (`position: relative` or `sticky`): its grip lies on its right edge.

## What the person does

- **Drag the right edge of a header** to make the column wider or narrower. A double-click on the edge gives the
  column its own width back. Once a column has a width, the table no longer stretches to fill its room.
- **Click the ellipsis** of a cut value — within 16 px of the cut end — to move the cut to the other end: cut on the
  left, the end of a value shows (a file name's timestamp); cut on the right, its start. The whole column moves, so
  its rows stay alike. A click anywhere else on the value is the page's own.

## A list that is no table

The cut works on its own: write each value with `Portail.cutText(text, "your-class")`, keep the side in your own page,
cut on the left with `direction: rtl; text-align: left` on the box, and ask on a click:

```js
row.onclick = (event) => {
  const box = event.target.closest(".portail-cut");
  const side = list.classList.contains("cut-left") ? "left" : "right";
  if (box && Portail.onCutEnd(box, event.clientX, side)) list.classList.toggle("cut-left");
  else open(row);
};
```

## What is kept

`save` is given `{widths: {column: pixels}, cuts: {column: "left" | "right"}}` — only the columns the person changed.
Hand it back as `saved` on the next load; anything else in it is ignored.

The widths and cuts are style rules naming each column by its place, so rows added to the body have them without
another call. A cell spanning several columns (`colspan`) and a table nested in a cell keep their own.
