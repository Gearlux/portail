# Drawing a payload

A server often answers something to look at that is no picture: a table of counts, a histogram, a spectrum, a
cloud of points. `portail/payloads.js` draws such an answer from its JSON form, so every page built on portail draws
it the same way.

```html
<link rel="stylesheet" href="portail/shell.css">
<script src="portail/shell.js"></script>
<script src="portail/payloads.js"></script>
<script>
  const answer = await Portail.api("api/summary");
  document.getElementById("summary").innerHTML = Portail.drawPayload(answer);
</script>
```

## What it draws

The form says what it is under `payload`. The drawing follows that word and never the shapes of the arrays: a
series whose numbers fall is still drawn as lines, and four points on a line are still points.

| `payload` | the form | drawn as |
|---|---|---|
| `table` | `{columns: [{name, values}]}` | a column per name, a row per place |
| `table` | `{matrix: {rows: {title, labels}, columns: {title, labels}, values}}` | a grid with named rows and columns |
| `series` | `{x: {label, unit, values, step}, y: {label, unit}, lines: [{name, values}]}` | a line per entry of `lines`; with a `step` and one line, a bar per bin |
| `scatter` | `{x: {…}, y: {…}, ids: [...], value: {label, values, classes}}` | a point per id, coloured by `value`, named by its id on hover |

A `null` in a list is a value nobody has: a gap in a line, a point left out, `–` in a cell. An answer that carries
`error` instead of `payload` is drawn as its words, and a word this script does not know is said as such.

```json
{"payload": "series", "x": {"label": "width", "unit": "px", "values": [0, 10, 20], "step": 10},
 "lines": [{"name": "boxes", "values": [2, 8, 4]}]}
```

draws three bars, 25 %, 100 % and 50 % high, the x axis ticked `0 10 20 30` and named `width (px)` under them, the y
axis ticked `0 2 4 6 8` at their left.

## A matrix's ends

A matrix that carries `ends` — `{"better": "higher" | "lower", "best": "closest", "worst": "farthest"}`, the two
words optional (`best`, `worst`) — is drawn with its ends shown: each number tinted from blue (better) to red (worse);
the highest and the lowest cell marked ▲ ▼, outlined, their row and column lit, and both named in a line under the
table; in each row, its best cell underlined and its worst underlined dotted, the words saying which is which. A
square matrix, whose columns name its rows, leaves its diagonal (a row against itself) out of all of these; ends that
are alike mark nothing. Without `ends` a matrix is plain numbers. recordstream's own forms carry no `ends`: a page
adds it to a matrix whose numbers are a measure with a better end.

## A table's rows in another order

A page that lets its tables' rows be dragged into another order hands `drawPayload` the order it keeps, under a key
of its own, and wires the dragging once:

```js
el.innerHTML = Portail.drawPayload(answer, { rows: { key: "confusion", order: kept.confusion || [] } });
Portail.dragRows(el, (key, names) => { kept[key] = names; save(kept); /* and draw again */ });
```

The rows `order` names come first, in its order, then every other as it comes; a matrix whose columns name the same
labels as its rows takes its columns in the same order, so the diagonal stays the diagonal. A table of columns is
ordered by its first column's values. A row is grabbed anywhere and let go over another row of the same table: above
it or below it, by the half it is let go in. `save(key, names)` gets every row name of that table in the new order;
the page keeps it where it likes and draws the table again. A table of the page's own is dragged the same way when it
carries `data-row-order="<key>"` and each row that moves `data-row="<name>" draggable="true"`; `Portail.rowsInOrder(names,
order)` gives the places of `names` in an order.

## The axes

A series and a scatter are drawn with both axes: the y axis' name and unit over the plot and its ticks at its left,
the x axis' ticks and its name and unit under it, a light grid line through every tick, and the names of the lines
(or of the classes of a scatter) in a row of their own. A tick is a round value — the step 1, 2 or 5 times a power of
ten — about four along y and three along x, so the values still stand apart in a plot 180 px wide.

A large or a small step is counted in its SI prefix, which goes on the unit:

```json
{"payload": "series", "x": {"label": "frequency", "unit": "Hz", "values": [1928750000, 1941237792.97]},
 "y": {"label": "PSD", "unit": "dBm/Hz"}, "lines": [{"name": "PSD", "values": [-110.4, -60.2]}]}
```

is ticked `1930 1935 1940` along `frequency (MHz)` and `-110 -100 -90 -80 -70` under `PSD (dBm/Hz)`; a time axis of
twenty milliseconds is ticked `5 10 15` along `time (ms)`. An axis with no unit, or a dB unit (a prefix on a
logarithm means nothing), writes the prefix after each value instead: `0 20µ 40µ`.

## Colours

The points of a scatter, and the lines of a series with more than one, take eight hues in a fixed order, the order
in which their values first appear, then grey. A page that keeps its own colours for its labels hands them over:

```js
Portail.drawPayload(answer, { colour: (label, classes, value) => myColours[value] });
```

`label` is what the points are coloured by (`value.label`), `classes` the values met in the order they first
appear, `value` the one asked about.

A scatter's points are drawn in their order, the last on top. To put one class over the others without changing a
colour, a server sends the points in the order to draw them and names the colours' order in `value.classes`:

```json
{"payload": "scatter", "ids": ["b", "a"], "x": {"values": [2, 1]}, "y": {"values": [2, 1]},
 "value": {"label": "class", "values": ["dog", "cat"], "classes": ["cat", "dog"]}}
```

draws the cat over the dog, the cat in the first hue; a class `classes` does not name takes its colour after them, in
the order the points name it.
