# portail Mandates

Rules only. The reasons are in [`docs/architecture.md`](docs/architecture.md), usage is in the [README](README.md).
Root `AGENTS.md` rules are not repeated here.

## Current state

- **What it is:** the framework a workspace web app is built on. An app serves ONE object (its workspace) behind a
  Flask page and is managed from the command line; portail holds everything that does not depend on what the
  workspace holds: serving (foreground or detached), `stop` / `restart` / `list` by the server's identity (and
  `portail list`, every installed app's servers), the browser opened on an answer, the page's shell (`/api/meta`, ⏻, ↻, every open page told when its server goes), the
  panes' layout (every pane dragged beside another), a table's columns (resized, cut at either end), the jobs (background work with its progress and a stop), the
  MCP server base, and the filter language a records list is searched with.
- **The seam** (`portail/spec.py`): an app supplies an `AppSpec` (its name, CLI module, default port, state folder,
  whether its workspace is a `"file"` or a `"folder"`, `Hooks`) and a workspace implementing the `Served` protocol
  (`host`, `port`, `path`, `template`, `title`, `state_dir()`, `info()`; optionally `options`, the app's own serving
  options, and `page`, the part of the address its browser tab opens on). portail imports nothing of any app.
- **Module map:** `spec` · `errors` · `serving` · `cli` · `web` (the shell, `pages`) · `web/static/` (vanilla JS, no
  build step: `shell.js`, `layout.js`, `columns.js`, `payloads.js`, `slices.js`, `sort.js`, `tags.js`, `server-events.js`) · `layout` (the
  layout's shape rule) · `jobs` · `mcp` · `query` · `protocols`.

## Rules

- **portail names no app built on it** — not in code, tests or docs (`tests/test_no_private_names.py`). An example
  uses the demo app of the tests.
- **The README, the CHANGELOG, the pages under `docs/` and the package description name neither the workspace this
  package is developed in nor its setup tool**: a reader has neither.
  (`tests/test_packaging.py::test_the_published_text_names_no_workspace_and_no_setup_tool`)
- **Every message names the app by `AppSpec.name`**, every file by the spec's state folder, every environment
  variable through `AppSpec.env` — never a literal app name.
- **A server is found by its IDENTITY, from the LIVE `/api/meta` answer** (`app` = the spec's name), never from the
  registry copy alone, and a stop signals only the pids LISTENING on the ports of the servers it stops.
- **A release is a tag `v<version>` on `main`'s merge commit** of a PR from `dev/main`; `release.yml` publishes it.
  Each release raises every workspace floor to the newest release and runs the suite there, and a dependent's next
  release raises its `portail>=` the same way (user choice 2026-11-26).
- **Hooks never raise into serving**: a hook that fails is logged and serving goes on.

## Serving and the lifecycle commands

Usage: [`docs/serving.md`](docs/serving.md); reasons: [`docs/architecture.md`](docs/architecture.md) §2-12.

- **A stop never signals what does not answer as the app.** The fallback of a stop compares the IDENTITY (file, else
  `type:<template>`) the live `/api/meta` gives with what was named; a listener that does not answer as `spec.name` is
  refused (`refuse_a_foreign_holder`, the one wording for `stop` and `restart <port>`), never SIGTERMed — with no
  identity to compare too. (`tests/test_stop_choice.py::TestAPortServingSomethingElseIsRefused`,
  `::TestAStopSignalsOnlyTheServersItStops`, `::TestRestartingAPortSomethingElseHolds`) arch §2.
- **Pids come from `ss`, else `lsof`, and only for the ports stopped** — never `ps`; a lookup no tool can make is an
  error, never "nothing listens". (`tests/test_pids_listening.py`, `tests/test_stop_choice.py::TestARealProcessThatBindsNoPortOutlivesTheStop`) arch §3.
- **`portail list` finds an app only by its `portail.apps` entry point** (an `AppSpec`) and asks it through
  `serving.running_servers`, the probe `<name> list` uses; a server's line is `cli.server_line` in both. An entry point
  that does not load as an `AppSpec` is one line naming why, never a stop of the listing.
  (`tests/test_portail_list.py`)
- **A port names a server exactly as its workspace does**; a file or type spelled like a number wins.
  (`tests/test_stop_choice.py::TestAPortNumberNamesTheServerOnIt`)
- **The port-conflict ask lives in the CLI side (`serving.resolve_port_conflict`), never in `Server`.** A saved
  workspace keeps its port (another workspace asks `[Y/n]`, a foreign program is `serve()`'s located error); a type
  workspace takes the next free port unless `--port` names it; a busy port is never registered.
  (`tests/test_auto_port.py`) arch §4.
- **`--background`: the conflict settles before the fork, the child's argv is REBUILT, it runs from `neutral_cwd()`,
  the parent returns only on an answer; a workspace already answering starts no child.** (`tests/test_background.py`,
  `tests/test_browser_open.py::TestABackgroundStartWhileTheSameWorkspaceRuns`) arch §5.
- **A workspace's `page` is read by `open_browser` alone** (`serving.page_of`): never registered, never in `info()`,
  never handed to a `--background` child or a restart. (`tests/test_browser_open.py::TestAWorkspaceThatNamesItsPage`)
- **The browser opens only on an ANSWER**; `--browser` defaults `new` (serving) / `never` (restart); the suite never
  opens a real tab (`conftest.browser_opens`). (`tests/test_browser_open.py`) arch §6.
- **`Hooks.prepare` runs in the terminal before `register_server`** (a `-b` child is handed `spec.env("prepared")`);
  `Hooks.starting` before the app answers. (`tests/test_background.py::TestWhatTheChildIsAskedToDo`) arch §7.
- **One way out:** SIGTERM / SIGHUP take Ctrl+C's path; the `finally` tells the pages FIRST, then `Hooks.leaving`;
  never a second shutdown path. (`tests/test_pages_told_when_leaving.py::TestServeTellsThePagesOnEveryWayOut`) arch §8.
- **⏻ is SIGTERM to itself, ↻ is `<name> restart <port> --background` launched** — each after its answer is sent, both
  refused unless `serve()` holds the handler (`_ends_on_sigterm`). (`tests/test_exit.py`,
  `tests/test_restart_button.py`) arch §9.
- **Every page hears `leaving`** through ONE shared worker per server (dedicated-worker fallback); `why=restart` only
  when the workspace comes back on the same host and port. (`tests/test_pages_told_when_leaving.py`) arch §8.
- **A never-saved workspace is continued only through `Hooks.continued`**; the record is written by the process that
  binds; an emptied head ends the walk; a saved workspace's port is never taken by a stopped one unless `--port` names
  it. (`tests/test_continue_unsaved.py`) arch §10.
- **"Is this a workspace on disk" is asked in ONE place** (`Lifecycle.is_workspace`: a file, or a folder for
  `AppSpec(workspace="folder")`) — never `Path.is_file()` in a command. Nothing is read from a folder workspace before
  it is served. A workspace's `options` ride into a `--background` child (`serving.background_command`) and a restart
  (the named ones, else the running server's); an app without options gets the argv it always got.
  (`tests/test_folder_workspace.py`) arch §11b.
- **The shell adds `/api/workspace` only when the app routes none**; `/api/meta` is always the shell's.
  (`tests/test_folder_workspace.py::TestAnAppsOwnWorkspaceRoute`) arch §11a.
- **Every address the page uses is RELATIVE**; the shell's files live under `/portail/`.
  (`tests/test_shell.py::TestEveryAddressIsRelative`) arch §11.
- **The suite never reaches a live server**: every request of the lifecycle goes through `serving._urlopen`, which
  `conftest._no_live_http` closes; a test that needs HTTP opens it itself. Real processes in tests run on free ports
  with their own HOME — never a port of the operator's, never a stop of a process the test did not start.

## The panes' layout

Usage: [`docs/layout.md`](docs/layout.md); reasons: [`docs/architecture.md`](docs/architecture.md) §20.

- **One tree of rows and columns holds every pane** (`Portail.layout`): a node is `pane`, `row` or `column` with an
  optional `share` (room beside its siblings, never pixels); a pane is named once. `portail.layout.checked_layout` and
  `layout.js`'s `parsed` are the ONE shape rule written twice — a change to one is a change to both; a saved tree that
  is no layout draws the default. (`tests/test_layout.py::TestTheLayoutRuleOnTheServer`,
  `::TestTheFirstLayout::test_a_saved_layout_that_is_no_layout_draws_the_default`)
- **A drop wraps its target** in a split of the drop's direction, the two sharing the target's room, then the tree is
  put in its one form (a split of one child is that child; a split inside one of its own direction joins it, each child
  keeping its room). The zone is the target's edge nearest the pointer; within `EDGE_PX` of the whole layout's edge
  the target is the whole layout. (`tests/test_layout.py::TestADrop`, `::TestTheLayoutsOwnEdges`)
- **The page's own elements are moved, never built again, and only when their place changed** — an open or a close
  moves nothing (an element taken out of the document and back loses its scroll). A pane not `shown` takes no room
  and keeps its leaf; one outside the layout's own containers is left where the page put it.
  (`::test_the_moved_pane_is_the_same_element_and_keeps_what_it_holds`, `tests/test_layout.py::TestClosedPanes`)
- **A press under 4 px is the handle's own click**; a drag swallows the click after it. `save(tree)` is called once
  per drop, once per border let go and once per arrow key on a focused border — never for the first layout, an `add`,
  an open, a close or a fold. (`::test_a_press_that_barely_moves_is_a_click`, `tests/test_layout.py::TestTheBorders`)
- **A pane not `shown` is not displayed** (the layout sets `display: none` and takes it back); a `folded` one takes its
  own size (`flex: 0 0 auto`), a split of folded panes too, and a border moves room only between the OPEN panes around
  it. Only the room the shares divide moves: a pane's padding and border are its own (`mover`), and every pane is
  `border-box`. (`tests/test_layout.py::TestFoldedPanes`, `::test_a_pane_not_shown_takes_no_room_even_with_padding`,
  `::test_a_border_follows_the_pointer_beside_panes_with_padding`)

## A table's columns

Usage: [`docs/columns.md`](docs/columns.md).

- **Widths and cuts are style rules by a column's place**, so rows added later need no call; they reach the table's
  own cells only, never a `colspan` cell or a nested table; a dragged width is `!important`, over the page's own style.
  (`tests/test_columns.py::TestWhatTheRulesReach`)
- **Whether a click is on an ellipsis is asked in ONE place** (`Portail.onCutEnd`), by the table and by a page's own
  list alike. (`tests/test_columns.py::TestAListThatIsNoTable`)
- **A grip's press and an ellipsis' click are taken in the capture phase**: neither is the header's click nor the
  row's; any other click is the page's own. `save(state)` is called once per drag let go, per reset and per cut
  moved — never for the first draw or a `refresh`. (`tests/test_columns.py`)

## A payload drawn

Usage: [`docs/payloads.md`](docs/payloads.md).

- **A payload is drawn by the word it carries** (`Portail.drawPayload`): `payload` is `table`, `series` or
  `scatter`, and the drawing never reads the shape of an array to decide what it is (a falling series is lines, four
  points are points). A `null` is a gap, a left-out point or `–`; an `error` is drawn as its words. The colours are
  the caller's to give (`colour(label, classes, value)`), else eight fixed hues then grey. The forms are
  recordstream's `payload_json`; a change there is a change here. (`tests/test_payloads.py`)

## Jobs, the MCP server base, the filter language, the protocols

Usage: [`docs/jobs.md`](docs/jobs.md), [`docs/mcp.md`](docs/mcp.md), [`docs/query.md`](docs/query.md); reasons:
`docs/architecture.md` §13-19.

- **A job is stopped only by its own work:** `Jobs.stop` sets a flag and answers; `stopped` is set by a work that
  READ the flag (`stop_asked`) or was thrown out by `check_stop()` — never by the stop itself, never by
  interrupting an op. One job per key; a second start answers the running one. `portail.jobs` imports no Flask and
  mounts no route. (`tests/test_jobs.py`) arch §19.
- **The MCP server is a CLIENT of the served page:** every tool answers in-band and never raises, never starts the
  app, and the process always starts. The user picks the server — `port`, else the SDK's `Resolve`/`Elicit` question,
  never `ctx.elicit()`; an "always" answer is kept per client name in `spec.state_dir() / "mcp-clients.json"`.
  (`tests/test_mcp.py`) arch §13-14.
- **`mcp` is the `[mcp]` extra:** only `portail/mcp.py` imports the SDK, nothing in portail imports `portail.mcp`,
  and nothing imports `anthropic` / `pydantic_ai`. (`tests/test_llm_free.py`) arch §16.
- **The filter language has no flags of its own:** an app declares its flag words (`flag_pairs`) mapped to state keys.
  (`tests/test_query.py`) arch §17.
- **A slice is a filter kept under a name, and checked by ONE rule** (`query.checked_slices`, user choice 2026-11-30:
  each app keeps `{name: filter}` in its workspace file): a blank or repeated name, or a filter `parse` cannot read
  (read without the app's flags and aliases), is refused naming the slice; the order given is the chips' order.
  `Portail.slices` (`slices.js`) draws them beside the page's filter and keeps nothing itself: the page hands it its
  filter, its apply and its save. A chip is lit while the filter applied is its own; its handlers are SET on the
  element, so a row made again answers each click once. (`tests/test_query.py::TestASliceIsANamedFilter`,
  `tests/test_slices.py`)
- **A list's sort is ONE spelling, and a random order is a seed** (user request 2026-11-30: "1 entry per property
  with next to it up / down / random", the implementation shared): `[-]<key>` (no key: the list's own order), or
  `?<seed>` — `query.random_seed` reads it (a seed that is no whole number is a `QueryError`), `query.shuffled` places
  each item by a hash of the seed and its id, never its position, so the pages, a reload and a filter keep the order.
  `Portail.sort` (`sort.js`) is an entry per key with ↓ ↑ random beside it and keeps nothing itself: the page hands it
  its keys, its sort and its apply; a key picked keeps the direction, random greys the keys and applies a new seed, a
  sort by a key not offered gets an entry of its own; `Portail.sortOf` / `sortText` read and write the spelling.
  random is a word: ⤨ and ⤮ were drawn too small to read at a list's font size. (`tests/test_query.py::TestARandomSort`,
  `tests/test_sort.py`)
- **Tags are drawn by two pieces that keep nothing themselves** (`tags.js`, user picks 2026-12-01): `Portail.tagRow` (a
  thing's tags as chips, × takes one away, `+ tag` offering the tags in use that the thing lacks, most used first;
  Enter adds the offer chosen or the word typed; a refusal is toasted and the word stays in the field) and
  `Portail.tagMenu` (`tags ▾`: a `− word +` line per tag with its count). The menu WRITES the filter, never a filter
  state of its own: `Portail.tagTerms(filter, word, how, key)` is the one rule — `+` adds the word to the one
  `<key> has a, b` term (ANY of them), `−` writes `<key> != word`, a lit sign takes the word out, a word is never in
  both, every other term is kept in its place. A menu made again on the same button closes the one open.
  (`tests/test_tags.py`)
- **The protocols are structural** (`typing.Protocol`): a domain implements them without importing portail.
  (`tests/test_protocols.py`) arch §18.
