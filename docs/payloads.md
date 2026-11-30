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
| `series` | `{x: {label, unit, values, step}, lines: [{name, values}]}` | a line per entry of `lines`; with a `step` and one line, a bar per bin |
| `scatter` | `{x: {…}, y: {…}, ids: [...], value: {label, values}}` | a point per id, coloured by `value`, named by its id on hover |

A `null` in a list is a value nobody has: a gap in a line, a point left out, `–` in a cell. An answer that carries
`error` instead of `payload` is drawn as its words, and a word this script does not know is said as such.

```json
{"payload": "series", "x": {"label": "width", "unit": "px", "values": [0, 10, 20], "step": 10},
 "lines": [{"name": "boxes", "values": [2, 8, 4]}]}
```

draws three bars, 25 %, 100 % and 50 % high, over an axis written `0 · width (px) · 30`.

## Colours

The points of a scatter, and the lines of a series with more than one, take eight hues in a fixed order, the order
in which their values first appear, then grey. A page that keeps its own colours for its labels hands them over:

```js
Portail.drawPayload(answer, { colour: (label, classes, value) => myColours[value] });
```

`label` is what the points are coloured by (`value.label`), `classes` the values met in the order they first
appear, `value` the one asked about.
