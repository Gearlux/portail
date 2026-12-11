# The filter language (`portail.query`)

One predicate language for searching a records list by what each record CARRIES. A record is a dict of entries; every
term is a test against an entry, so a class, a filename and a box label all go through the same parse and the same
comparison. `portail.query` imports nothing beyond the standard library.

## Grammar

Terms are joined by `and`; matching is case-insensitive. An `and` inside quotes is part of the value:
`dataset = "cats and dogs"` is one term.

| term | matches when |
| --- | --- |
| `class = 7` / `class != 7` | the entry equals (does not equal) the value |
| `class has 7` | ANY value of a multi-valued entry equals it |
| `class has 3, 7` | …equals ANY of the listed values (a quoted value keeps its comma) |
| `snr 5..20` | ONE value lies between both ends, inclusive (`5..` / `..20` leave an end open) |
| `file ~ train/0` / `file !~ test` | the entry contains (does not contain) the text |
| `score > 0.8` | numeric comparison (`>`, `>=`, `<`, `<=`) — numbers compare as numbers, `10 > 9` |
| `class != @pred` | compare two ENTRIES — `@name` is "the value of that entry" |
| `gt != echo = vit` | a chain: adjacent pairs; an all-`!=` chain means every pair differs |
| `1935` | a text with no operator: the record's NAME holds it (quote `"a = b"` to search for an operator) |
| `edited` | a FLAG word the app declared (below) |

A negation over a multi-valued entry means NO value matches: `class != 7` is false for boxes labelled 3 and 7.
A record missing an entry never satisfies a test about it. A query that cannot be read raises `QueryError`, whose
message says what to write.

## Using it

```python
from portail.query import entry_values, flag_pairs, parse

FLAGS = flag_pairs("edited", "changed")  # edited, unedited, changed, unchanged

query = parse("class has cat, dog and score > 0.5 and unedited", aliases={"gt": "class"}, flags=FLAGS)

for record_id, record in records.items():
    state = {"name": titles[record_id], **edit_state(record_id)}  # what the record cannot know
    if query(record, state):
        ...
```

- **Entries are duck-typed.** `entry_values(entry)` unwraps `entry.values` / `entry.labels` (several values), else
  `entry.value`, else the entry itself; a list or tuple unwraps into its items. Use the same function wherever the app
  lists the values a term will be compared against (a class menu), so the two never drift apart.
- **`numeric(text)`** is the number test every comparison uses (`None` when not a number) — public so a range slider
  decides "is this entry numeric?" by the same rule.
- **What to read.** `query.keys` names the entries the query mentions (read only these), `query.state_keys` the state
  keys its flags read, `query.names` the texts a name must hold; `query.names_only` is true when the query tests names
  and nothing else, answered without reading a record. An empty query is falsy and matches everything.
- **Aliases** map a word to the entry it stands for: with `{"gt": "class", "echo": "echo.class"}`, `gt != echo`
  compares two entries. A quoted value is always a literal, and a value inside a `has` list is always a value.

## Flags

A record cannot know what the app keeps beside it — whether the person edited it, starred it, reviewed it. The app
hands that state in as `query(record, state)` and declares the bare words that read it:

```python
parse("starred and unseen", flags={"starred": "fav", "unseen": "!seen"})
```

`flags` maps each WORD to a STATE KEY; `!` in front of the key means "the key is false". `flag_pairs(*keys,
negation="un")` writes both words of each key. With no flags declared (the default) every bare word is a name term.
Keeping state beside the record rather than inside it is what stops the app's own state leaking into the data a record
is written back as.

## Slices

A slice is a filter kept under a name, so a person picks a part of the data by its name — `val`, `cats`, `strong`
— and every view of the list follows it. An app keeps its slices in its workspace file, `{name: filter text}`, in the
order of their chips, and checks them with `checked_slices` before it keeps them:

```python
from portail.query import checked_slices

checked_slices({"val": "split = val", "strong": "score > 0.8"})   # {"val": "split = val", "strong": "score > 0.8"}
checked_slices({"broken": "class ="})   # QueryError: the slice 'broken': … no value …
```

A blank name, a name given twice and a filter that cannot be read are refused, naming the slice. The filters are read
without the app's flags and aliases: those change what a word means, never whether a text can be read.

The page shows them as a row of chips beside its filter, `portail/slices.js` (load it after `portail/shell.js`):

```js
const row = Portail.slices(document.getElementById("slices"), {
  slices: () => workspace.slices,            // read each time the row is drawn
  filter: () => appliedFilter,               // the filter the page has applied now
  apply: (text) => applyFilter(text),        // the page's own way; "" clears it
  save: (slices) => postJson("api/slices", { slices }),   // keep the whole map; a refusal throws its words
});
row.draw();   // again whenever the filter or the slices change
```

- A chip applies its slice, and is lit while the filter applied is its own, however it got there; a click on the lit
  chip clears the filter.
- `+ slice` keeps the filter applied under a name it asks for (greyed while no filter is applied).
- A right-click renames a chip in its place; an empty name deletes it. A name another slice has is refused.
- A save the app refuses is said in its words and changes no chip. `ask(question, suggested)` replaces the browser's
  own question box, which a page may prefer to draw itself.

## The sort

A list's sort is text, spelled the same in every app:

| sort | the list |
|---|---|
| `""` | in its own order |
| `-` | in its own order, the last first |
| `score` | by `score`, the lowest first |
| `-score` | by `score`, the highest first |
| `?4821` | in a random order, the one the seed `4821` gives |

The server puts a list in that order with ONE call:

```python
from portail.query import ordered

rows = ordered(rows, sort, lambda row, key: row.get(key), key=lambda row: row["id"])
```

`value(row, key)` answers what a row holds under a key; `key` answers its id, for a random order. The rule:

- a missing or empty value (`None`, `""`, `[]`) comes last, whichever the direction;
- a list is placed by its first value;
- a number (`"12"` and `True` count) by its value, before every text whichever the direction; a text case ignored;
- rows of equal value keep the list's order.

Which keys a list may be sorted by is the app's to say before it asks.

A random order must stay the same while the page asks for the list page by page, and after a reload, so it carries a
seed: `random_seed(sort)` reads it (`4821` for `"?4821"`, `None` for any other sort; `"?soon"` is a `QueryError`) and
`shuffled(items, seed, key)` places each item by a hash of the seed and its id, never by its position. So the same seed
gives the same order, and the items a filter keeps stay in the order they had among the others.

The page shows the sort as one control, `portail/sort.js` (load it after `portail/shell.js`): an entry per key, and
↓ ↑ random beside it.

```js
const control = Portail.sort(document.getElementById("sort"), {
  keys: () => [{ key: "", label: "dataset order" }, { key: "score", label: "score" }],
  sort: () => appliedSort,                   // the sort the page applies now
  apply: (text) => applySort(text),          // the page's own way
});
control.draw();   // again whenever the keys or the sort change
```

- ↓ and ↑ sort by the key shown; the order applied is lit. Picking another key keeps the direction.
- random applies a new seed, and greys the keys until ↓ or ↑ sorts by the key shown again. random again is another
  order.
- A sort by a key the keys do not hold yet gets an entry of its own, so the control never names another order than
  the list's.
- `Portail.sortOf(text)` reads a sort as `{key, order, seed}` (`order`: `up`, `down` or `random`) and
  `Portail.sortText(sort)` writes it back, for a page that keeps the key and the direction apart.

## Tags

A tag is a word kept beside a record — `suspect`, `hard` — and the list reads a record's tags as an entry, `tags`, a
list of words. The filter tests it like any multi-valued entry: `tags has suspect`, `tags has hard, suspect` (any of
them), `tags != junk` (the record lacks it; a record without tags lacks every one).

The page has two pieces for them, `portail/tags.js` (load it after `portail/shell.js`). A thing's tags, as a row of
chips with `+ tag`:

```js
const row = Portail.tagRow(document.getElementById("record-tags"), {
  tags: () => record.tags,                                  // read each time the row is drawn
  offered: () => [{ tag: "hard", count: 12 }],              // the tags in use, offered while typing
  add: (word) => postJson("api/tags", { ids: [record.id], add: [word] }),       // a refusal throws its words
  remove: (word) => postJson("api/tags", { ids: [record.id], remove: [word] }),
});
row.draw();
row.focus();   // the cursor in + tag: a page's own key for it
```

- × beside a chip takes the tag away; typing offers the tags in use that the thing lacks and that hold the text, the
  most used first; ↓ ↑ choose an offer, Enter adds it or the word typed, and the field is ready for the next.
- A refusal is said in its words and the word stays in the field.

The filter's tags, as a menu that writes into the filter:

```js
const menu = Portail.tagMenu(document.getElementById("tags-button"), {
  offered: () => [{ tag: "suspect", count: 37 }],   // read each time the menu opens
  filter: () => appliedFilter,
  apply: (text) => applyFilter(text),                // the page's own way
});
menu.draw();   // again whenever the filter changes: the button is lit while the filter holds a tag term
```

- A line per tag: `−` the tag, its count, `+`. `+` writes `tags has <word>` (a second `+` joins it: `tags has a, b`),
  `−` writes `tags != <word>`; a lit sign takes the word out again. Every other term of the filter is kept.
- `Portail.tagTerms(filter, word, how, key)` is that rule, for a page that writes a term without the menu; `key`
  (default `tags`) names another entry of words, a dataset's tags say.
