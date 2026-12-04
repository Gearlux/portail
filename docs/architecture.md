# portail — architecture

Decision records, each Context → Decision → Consequences: serving, the lifecycle commands and the page's shell
(§1-12, §21), the MCP server base (§13-16), the filter language (§17), the viewer's protocols (§18), jobs (§19), the
panes' layout (§20) and the pieces of a records list (§22-24).

## 1. One seam: `AppSpec`, `Served`, `Hooks`

**Context.** The lifecycle of a workspace web app — serve, find again, stop, restart, tell its pages — is the same
for every app; what the workspace holds is not.
**Decision.** An app hands portail an `AppSpec` (its name, CLI module, default address, state folder, hooks) and a
workspace implementing `Served` (`host`, `port`, `path`, `template`, `title`, `state_dir()`, `info()`). Every message
says `spec.name`, every file lives in `spec.state_dir()`, every environment variable is `spec.env(word)`.
**Consequences.** portail imports nothing of an app (`tests/test_no_private_names.py`); the suite proves it on a
demo app of its own (`tests/demo_cli.py`).

## 2. A server is found by its identity, from its LIVE answer

**Context.** A port says nothing about what serves it. Measured on an app with this lifecycle: a stop of a type that
was not running fell back to that type's default port and stopped a server serving another workspace file, reporting
a line that named no workspace.
**Decision.** `/api/meta` answers `{"app": spec.name, "title", "workspace": served.info(), "pid"}`. A server is the
app's when `app` is its name (`serving.app_at`); its identity is its file, else `type:<template>`, read from the LIVE
answer — the registry (`<state>/servers/<port>.json`, written around serving) only says where to ask. A fallback stop
of a port compares identities; a listener that does not answer as the app is refused, never signalled.
**Consequences.** A server too wedged to answer its status check is refused like a foreign program, and is ended with
`kill`. Do not bring back an identity-less SIGTERM to cover it. Pins: `tests/test_stop_choice.py`.

**Update 2026-12-03 — a busy server is asked again before it is pruned.** Measured: an editor of an app on this seam,
on a machine running a test suite on eight workers, answered `/api/meta` later than the one-second probe; discovery
left it out and pruned its registry entry. That app's `stop <port>` still stopped it (the port's own fallback), but
had asked the editors found BEFORE the stop what they held unsaved, so it never said where the work was kept. Now a
REGISTERED port that is still taken (`port_in_use`) and gives no answer in a second is asked once more, for up to
`_BUSY_PROBE_SECONDS` (10 s), and is pruned only when that ask too gets no answer as the app. A port nothing listens on
is still pruned at once, and an unregistered candidate (the default port) is never asked twice: the wait is paid only
for a server the registry says was started. Pins: `tests/test_stop_choice.py::TestDiscovery`.

## 3. A stop signals only the pids LISTENING on the ports it stops

**Context.** Measured: a stop that believed it ended the last server swept every process of the app's MCP server
found by command line — the user's other sessions lost their tools. And a hung `lsof` read as "nothing listens"
reported a running server as stopped.
**Decision.** `pids_listening` asks `ss` first and `lsof` as the fallback; neither answering is an error, never an
empty port. `stop_port` sends SIGTERM to those pids, SIGKILL after `_STOP_WAIT_SECONDS` (30 s). Nothing is ever
found by `ps`.
**Consequences.** A process that binds no port outlives every stop; its life is whoever started it. Pins:
`tests/test_pids_listening.py`, `tests/test_stop_choice.py::TestAStopSignalsOnlyTheServersItStops`.

**Update 2026-12-03: the wait before SIGKILL is 30 s, not 5 s.** Measured: on a machine with a load average of 28 on
12 cores, an app's `restart <port>` SIGKILLed its server (exit -9) while that server was still keeping its unsaved work
on the way out — the 5 s had passed. A server that exits sooner ends the wait at once (it is polled every 0.2 s), so
only a server that ignores SIGTERM pays the longer wait. Pin: `tests/test_stop_choice.py::TestTheSignalsAStopSends`.

## 4. A new workspace finds its own port, a saved one does not

**Context.** A second workspace started on a port the first one serves silently got the first one's URL; a type
workspace is a new workspace each time, while a saved file's port is what other commands talk to.
**Decision.** `resolve_port_conflict`: the same saved workspace keeps the already-running report; another workspace
asks `[Y/n]` (no terminal: refuse, naming `--auto-port`); a program that is not the app is left to `Server.serve`'s
located `PortInUseError`. `workspace <type>` turns `--auto-port` on unless `--port` names the port: it then takes the
next free port whoever holds the default. The ask lives in the CLI side, never in `Server`.
**Consequences.** The suite reads the default port free (`conftest._the_default_port_reads_free`), so a machine's own
listener never decides a test. Pins: `tests/test_auto_port.py`.

## 5. Serving detached waits for an answer

**Context.** A detached process that died on a bad workspace left a prompt, no server, and nothing said; a child
started while the same workspace already answered printed `serving … background pid N` for a child that had exited.
**Decision.** The port conflict settles BEFORE the fork, in the terminal; the child's argv is REBUILT
(`python -m <spec.cli_module> open|workspace … --port N --browser never`), never replayed from `sys.argv`; the child
runs from `neutral_cwd()` (a mono-repo checkout shadows installed packages when a child runs from it); the parent
returns once `/api/meta` answers, raises with the child's last output when it dies first, and says "still starting"
after 30 s. A workspace already answering starts no child.
**Consequences.** Pins: `tests/test_background.py`, `tests/test_browser_open.py`.

## 6. The browser opens on an ANSWER

**Context.** A tab opened before werkzeug binds shows the browser's "cannot connect" page; a restart that opened a tab
each time left one more per edit.
**Decision.** `--browser new` (default of the serving commands) opens a tab only on a server THIS command started,
from a thread (`<name>-browser`) that asks `/api/meta` until it answers, ended and joined when serving returns;
`always` also opens the already-running report's server; `restart` defaults to `never`. A background start's terminal
opens the tab; the child gets `--browser never`.
**Consequences.** The suite records every address (`conftest.browser_opens`). Pins: `tests/test_browser_open.py`.

## 7. `prepare` runs in the terminal, before the registry

**Context.** Measured: a `list` during an 8 s page build pruned the registry entry of the server still building, and
that server was invisible to `list`, `stop` and the MCP tools from then on; a check run in a background child spoke
where nobody read.
**Decision.** `Hooks.prepare` runs in `serve_workspace` before `register_server` — for `--background` in the terminal,
and the child is handed `spec.env("prepared")` so it does not run it again. `Hooks.starting` runs in the serving
process before the app answers. A port already taken prepares nothing.
**Consequences.** Pins: `tests/test_background.py::TestWhatTheChildIsAskedToDo`.

## 8. One way out — and the pages are told first

**Context.** Before, a stop left every tab looking alive until a click failed; SIGTERM and SIGHUP ended the process at
once, losing unsaved work.
**Decision.** `Server.serve` (on the main thread) maps SIGTERM and SIGHUP to Ctrl+C's way out. Its `finally` calls
`tell_pages_leaving` FIRST — `leaving {why, pid, kept_in, kept_until}` down every `/api/events` stream, at most a
second, never raising — then `Hooks.leaving`. `why` is `exit` unless `<name> restart` POSTed
`/api/leaving {"why": "restart"}` before its SIGTERM, and only when the workspace comes back on the same host and
port. The page listens through ONE shared worker per server (six HTTP/1.1 connections per server for ALL tabs),
falling back to a dedicated worker when the shared one never opened while the page's own request answers (an
embedded browser pane keeps shared workers off the network). A drop with no word shows "not answering" after three
seconds, hidden when the stream answers again.
**Consequences.** A kill -9 cannot tell anything. Pins: `tests/test_pages_told_when_leaving.py`.

The same stream carries an APP's own word: `publish(app, name, data)` (`portail.web.pages`) sends `event: app`
`{name, data}` to every open page, and the shell hands `data` to every `Portail.onServer(name, fn)`. The worker passes
it on and keeps none of it for a tab that connects later: an event says something changed, never what a page must
hold, so a page that missed one reads the state again. Pins: `tests/test_app_events.py`.

## 9. ⏻ is the stop's own signal; ↻ is the restart command, launched

**Context.** A second shutdown path (an `os._exit`, a socket close) would skip what the one way out does; a restart
logic of the page's own would drift from the command line's.
**Decision.** `POST /api/exit` answers `Server.exiting()` FIRST, then `call_on_close(stop_serving)` sends this process
SIGTERM. `POST /api/restart` answers `restarting()` (`{pid, log}`), then launches `python -m <cli_module> restart
<port> --background` in a session of its own, from `neutral_cwd()`, its output in `<name>-restart.log`. Both are
refused (400) unless `serve` holds the signal handler (`_ends_on_sigterm`): a server inside another program is never
signalled. The page asks only before losing a SAVED workspace's changes, replaces itself BEFORE `window.close()`
(Chromium refuses to close a tab with history), and after ↻ polls `/api/meta` until its `pid` changes.
**Consequences.** Pins: `tests/test_exit.py`, `tests/test_restart_button.py` (each with a real child process).

## 9a. Opening another workspace from the page is the restart command too

**Context.** A person who starts an app with nothing named has to remember where their workspace files are and type
one. A page that swapped the served object inside the running process would be a second way to open a workspace,
apart from the command line's (its checks, its options, its registry entry).
**Decision.** Every workspace FILE served is listed in `<state>/recent-workspaces.json` (`remember` → `record_recent`:
path and time, twenty kept, a file once; `recent_workspaces` leaves out what is gone). `GET /api/recent` answers the
list. `POST /api/open {path}` answers `Server.opening(path)` FIRST, then launches `python -m <cli_module> restart
<path> --port <this port> --background` exactly as ↻ launches its own — one launcher (`_launch_restart`). A path that
is not whole, names nothing, or is the workspace shown is refused; a workspace another server already shows answers
that server's `url` and launches nothing, so one file is never served twice. `Portail.mountRecent` draws the list and
keeps nothing; the page decides where it is shown.
**Consequences.** A file that exists but is no workspace is found only by the launched command: the server stays, and
the page names the restart's log after its wait. Pins: `tests/test_recent_workspaces.py` (one with a real child
process).

## 10. A restart continues a never-saved workspace — when the app says how

**Context.** Measured on an app with this lifecycle: a restart of a never-saved workspace came back EMPTY in a new
temp folder, and the next start removed the old folder with the person's work in it.
**Decision.** With `Hooks.continued`, a restart that names a never-saved workspace — bare (the last served was one),
by its port, or by the type of the one running or served last — continues it in its own folder. The serving process
records it (`unsaved-workspaces.json`, most recent first, only when it binds); `last_unsaved` walks past untouched
stopped ones (`Hooks.holds_work`) and gives up when the head's folder is gone or EMPTIED (a Save moved it — an older
one is not "the one served last"). A running one is stopped first (it keeps its work on its way out); a stopped one
is refused when a SAVED workspace serves its old port now; `--port` moving it stops what serves the destination,
and a foreign holder there is refused before anything stops. `--background` hands the folder down in
`spec.env("continue_folder")`, popped by the first start reading it. A stop says where the work is and which restart
continues it; a fresh start warns once and starts.
**Consequences.** Without the hook nothing is recorded, kept or continued. What the folder holds, and the refusal of a
document the app cannot load, are the app's (`serving.continue_command` names the restart that reaches it). Pins:
`tests/test_continue_unsaved.py`.

## 11. Every address the page uses is relative

**Context.** A path proxy serves an app under a prefix (`/proxy/8710/`); an absolute `/api/meta` leaves it.
**Decision.** The shell's files are served under `/portail/` (never an app's `/static`), and `shell.js` resolves every
address against its own location, one level up; the worker gets the stream's address from the page.
**Consequences.** Pins: `tests/test_shell.py::TestEveryAddressIsRelative`.

## 11a. The shell leaves `/api/workspace` to an app that answers it

**Context.** An app whose own page already joins through `GET /api/workspace` — with another answer than
`Served.info()` — could not mount the shell: two routes, one address.
**Decision.** `mount_shell` adds its `/api/workspace` only when the app routes none (the rule it has for `/`): mount
the shell AFTER the app's own routes. `/api/meta` stays the shell's — the app's identity is never the app's to answer.
**Consequences.** Such an app's ⏻ / ↻ question about unsaved changes reads the app's own answer; it carries `path`
and `dirty` there if it wants the question. Pins: `tests/test_folder_workspace.py::TestAnAppsOwnWorkspaceRoute`.

## 11b. A workspace may be a folder, and may carry serving options

**Context.** Measured with an app that serves a folder of files: `open <folder>` was refused as `workspace file …
does not exist`, `restart <folder>` as `neither a workspace file nor a type workspace`, and a `--background` child was
started without the app's own `--…-dir` option, because its argv is rebuilt from the path and the port.
**Decision.** `AppSpec.workspace` is `"file"` (the default) or `"folder"`: every place that asks "is this a workspace
on disk" asks `Lifecycle.is_workspace`, and nothing is read from a folder before it is served (no port of its own).
What the app opens with nothing named is remembered by its path when it has one. A workspace MAY carry `options`
(`Dict[str, str]`): `background_command` appends them as `--key value`, `info()` answers them, discovery keeps them
(`server_entry["options"]`), and a restart hands them to the app's `open_file` as keyword arguments — the ones named
on the command line, else the running server's. An app whose serving commands take such options registers those
commands itself and asks for the rest (`add_lifecycle_commands(commands=…)`).
**Consequences.** An app without options gets exactly the argv it got before. Options are text; the app converts.
Pins: `tests/test_folder_workspace.py`, the demo `tests/demo_folder_cli.py`.

## 12. Strict options

**Context.** Measured: `stop --port 8799` — an option `stop` did not have — fell through to the config overrides and
stopped the only running server.
**Decision.** The app builds its CLI with `LiquifyApp(strict_flags=True)` (its choice; portail's docs recommend it):
an undeclared option is refused naming the closest one.
**Consequences.** Pins: `tests/test_cli.py::TestAnUnknownOptionIsRefused`.

## 13. The MCP server is a client of the served page

**Context.** What an app's person opened, edited and is looking at lives only in the serving process. An MCP server
that rebuilt the workspace from its file would answer about a different workspace than the one on screen.

**Decision.** `portail.mcp` is a base for an MCP server that RELAYS to the page's HTTP API (`ServerChoice.call`).
The process always starts, never starts the app, and answers every failure in-band (`{"error": ...}`); with nothing
running the error names the app's start command (`start_hint`). Servers are found by `portail.serving.running_servers`
— the same identity-based discovery `stop` / `restart` / `list` use — imported at call time.

**Consequences.** A tool is a few lines: a route and its arguments. A tool reaches a client only when the client
reconnects the MCP process; restarting the web app does not refresh it. The page's routes are the one API both the
browser and the agent use, so the agent sees what the person sees.

## 14. The user picks the server, through the SDK's resolvers

**Context.** Several servers of one app may run. Picking one by a rule (the lowest port) talks to the wrong workspace
whenever the person works in another, silently.

**Decision.** `ServerChoice` settles a `Target` per call: a `port` argument names a server and becomes the
connection's; else the one chosen earlier while it runs (same host, port AND identity); else several running → the
client's user is asked, one running → used after a one-time "connect?" whose "always" answer is kept per client name
in `<state folder>/mcp-clients.json`. A client that cannot ask is refused while several run (naming the ports) and
connects when one runs. The question is a `Resolve`/`Elicit` resolver pair, never `ctx.elicit()`; the target
parameter (`Annotated[Target, choice.resolve]`) is filled by the resolvers and never advertised.

**Consequences.** The same question works on the older protocol (a request mid-call) and the newer one (an
input-required result and a retry) — the SDK carries both, so it is asked once. The choice lives on the `ServerChoice`
instance — one MCP process per client connection — so a reconnect starts with none, and two apps in one process keep
their own. A state folder that cannot be written loses the "always", never the connection.

## 15. The advertised schemas are LLM-safe, the capabilities tools-only

**Context.** Strict function-calling APIs (an OpenAPI-3.0 subset) reject `$ref`, `const`, `additionalProperties`;
and the SDK advertises resources and prompts unconditionally, which baits clients into `resources/list` and makes some
models report the server as not connected.

**Decision.** `liquifai.mcp.LLMSafeMCPServer` (MCP SDK 2.x `mcp.server.mcpserver.MCPServer`), which `make_server`
builds, runs every advertised
`input_schema` / `output_schema` through `confluid.sanitize_schema`, and drops the unimplemented request handlers,
deriving each method name from `request_type.model_fields["method"].default` so the tuple of request types is the one
source.

**Consequences.** Real calls are still validated against the original argument model. The class is liquifai's
(2026-12-04); portail holds no copy, and its `mcp` extra is `liquifai[mcp]`.

## 16. `mcp` is an optional extra

**Context.** Most uses of portail (serving, the lifecycle commands, the page's shell) need no MCP SDK, and the SDK
pins a major version that has moved module paths before.

**Decision.** `portail[mcp]` carries `mcp>=2.0`; `portail/mcp.py` imports it at module scope and nothing else in
portail imports `portail.mcp`. portail imports no LLM package at all (`tests/test_llm_free.py`).

**Consequences.** An app without the extra never loads the SDK; an app with an MCP server imports `portail.mcp` from
its own server module only.

## 17. One filter language, with the app's flags declared

**Context.** A records list is searched by what each record carries (`class = 7`, `class has 3, 7`, `snr 5..20`,
`class != @pred`) and by state the app keeps beside the record (whether the person edited it). The entries are typed
items of whatever data library the app uses; the state words differ per app.

**Decision.** `portail.query.parse(text, aliases=None, flags=None)` reads one grammar into a `Filter` applied to
`(record, state)`. Entries are unwrapped duck-typed (`values` / `labels`, else `value`, else the entry:
`entry_values`), so portail depends on no data library. FLAGS are a parameter: a mapping of word → state key,
`!key` for false (`flag_pairs` writes both words of a key); the default declares none, and an undeclared bare word is
a NAME term (`state["name"]`). `numeric` is public so an app decides numeric-ness by the comparison's own rule.

**Consequences.** An app declares its flags once and passes them on every parse; `Filter.keys`, `state_keys` and
`names` tell it exactly which entries, state and names to work out. State never enters the record, so it never reaches
what the app writes back. A declaration naming no state key is refused at parse time.

## 18. The viewer's shapes are structural protocols

**Context.** A records viewer draws canvases of recordings from collections opened from paths; the domain packages
that provide them must not import the app (the app depends on them).

**Decision.** `portail.protocols` defines `Extent` (a `{"x0","x1","y0","y1"}` dict) and the runtime-checkable
`Canvas`, `Recording`, `Recordings` and `Opener` protocols. `Canvas.tile` is typed `Any` so portail needs no array
library.

**Consequences.** A domain package conforms by shape alone; `isinstance` checks member presence, never signatures, so
the protocols document the contract and the tests of each implementation hold it.

## 19. Background work is a job: one list, one stop, no route

**Context.** A run over every record took minutes inside a request, with no progress and no stop; where an app had
several such runs, each grew a thread, a progress dict, a progress route and a page poll of its own. Two apps then
held two copies of one answer, differing in small ways: how the work stops, what a second start under a running key
does, the shape of the state.

**Decision.** `portail.jobs` holds the one mechanism. A `Job` carries a count (`done` of `total` `unit`), a message,
per-kind counts and its ending; `Jobs` starts each in a thread, one per key, and lists the running ones with the
last `KEPT` ended. A stop is cooperative: the flag is set at once and read between items, by `stop_asked` (the work
returns) or `check_stop()` (the work is thrown out, `JobStopped`); what was done is kept. A second start under a
running key answers the running job; an app that would rather refuse asks `running(key)` first. The state holds both
readings of an ending — the flags (`running`, `stopped`, `error`) and the one word `status`. portail mounts no route:
each app answers the list and the stop in its own shape.

**Consequences.** An app keeps a `Jobs` on its workspace and two routes. A failed work's `error` names the exception's
type; its `message` (`<title> failed: <text>`) is the line a page says. Jobs are never workspace content: a restart
empties the list.

## 20. Every pane sits in one layout, and moves by its handle

**Context.** A page of several panes had them in fixed containers: a column on the left, a column on the right, a
strip at the bottom, each container with dividers of its own. A pane could be resized inside its container but never
leave it, and each app wrote its own containers and dividers.

**Decision.** `portail/layout.js` holds every pane of a page in ONE tree of rows and columns whose ends name the
panes; `share` is a node's room beside its siblings (never pixels). A pane is dragged by its `data-pane-handle`; the
zone is the edge of the pane under the pointer nearest to it, and a drop wraps that pane and the dropped one in a split
of the drop's direction, the two sharing the pane's room. The tree is then put in its one form: a split of one child
is that child, and a split inside one of its own direction joins it, each child keeping its room. Within a few pixels
of the whole layout's edge the target is the whole layout — without it, no move could put a pane under all the others
again once no row runs the full width. The layout moves the page's own elements, and only those whose place changed:
moving an element out of the document and back resets its scroll, so an open or a close moves nothing. A pane the page
says is not shown is not displayed and keeps its leaf; one the page has put outside the layout's own containers is left
there. A page with a minimize button says a pane is FOLDED: it keeps its place at the size of its head, and a border
beside it moves room between the open panes around it — the behaviour such a page had before the layout. A border
moves only the room the shares divide (a padded pane drifted from the pointer by its padding otherwise), and it is a
focusable separator whose arrow keys move it. A press under 4 px is the handle's click, because a handle is often a button already. The page keeps the tree;
`portail.layout.checked_layout` is the same shape rule for an app that keeps it on the server.

**Consequences.** An app hands its panes to the layout and keeps no containers or dividers of its own. A saved tree
that is no layout draws the default, and a name the page never adds stays in the tree, so a layout survives a page that
lacks one of its panes.

## 21. `portail list` finds an app by its entry point

**Context.** Each app lists its own servers (`<name> list`). With several apps installed, seeing what runs meant one
command per app, and portail imports nothing of an app, so it cannot know their names.

**Decision.** An app names its `AppSpec` under the `portail.apps` entry points of its `pyproject.toml`. `portail list`
(`cli.list_apps`) loads every such entry point, sorted by name, and asks each spec through
`serving.running_servers` — the registry plus the default port, each verified by the app's own `/api/meta` answer,
the probe `<name> list` uses. A server's line is `cli.server_line` in both commands, with the app's name in front; an
app running nothing is `not running`. An entry point that does not load, or loads something that is no `AppSpec`, is
one line naming why, and the others are still listed.

**Consequences.** An app without the entry point is invisible to `portail list` and loses nothing else. Every
installed app's spec module is imported in one process, so two apps must not register their workspace class under one
configuration name (the README's step 2). Pins: `tests/test_portail_list.py`.

## 22. Slices, the sort and tags: one rule on the server, a page piece that keeps nothing

**Context.** A records list is filtered, sorted and tagged in every app that has one. Each app wrote its own controls
and its own spelling, and a control that kept its own state drifted from the filter the page had applied.

**Decision (2026-11-30, tags 2026-12-01).** The filter text is the one state. Each feature is a rule in
`portail.query` and a page piece that is handed what it reads, its apply and its save, and keeps nothing itself.

- A slice is a filter kept under a name. The app keeps `{name: filter}` in its workspace file; `checked_slices`
  refuses a blank or repeated name and a filter `parse` cannot read (read without the app's flags and aliases),
  naming the slice, and keeps the order given, which is the chips' order. `Portail.slices` (`slices.js`) draws the
  chips; a chip is lit while the filter applied is its own, however it got there.
- A sort is one spelling: `[-]<key>`, or `?<seed>` for a random order. `random_seed` reads the seed (one that is no
  whole number is a `QueryError`) and `shuffled` places each item by a hash of the seed and its id, never its
  position, so the pages of a list, a reload and a filter keep the order. `Portail.sort` (`sort.js`) is an entry per
  key with ↓ ↑ random beside it: a key picked keeps the direction, random greys the keys and applies a new seed, and a
  sort by a key not offered gets an entry of its own.
- Tags are drawn by `Portail.tagRow` (a thing's tags as chips; `+ tag` offers the tags in use that the thing lacks,
  most used first; a refusal is shown and the word stays in the field) and `Portail.tagMenu` (a `− word +` line per
  tag with its count). The menu writes the filter through `Portail.tagTerms(filter, word, how, key)`: `+` adds the
  word to the one `<key> has a, b` term, `−` writes `<key> != word`, a lit sign takes the word out, a word is never
  in both, and every other term keeps its place.

**Consequences.** A chip, a sort entry or a tag sign applies exactly what typing the same text does, so a list, a map
and anything else that reads the filter follow with no code of their own. A slice row is drawn again whenever the
filter changes, so its handlers are SET on the element, never added: a row made again answers each click once. `random`
is written as a word: the glyphs ⤨ and ⤮ were too small to read at a list's font size. A tags menu made again on the
same button closes the one open. Pins: `tests/test_query.py::TestASliceIsANamedFilter`, `::TestARandomSort`,
`tests/test_slices.py`, `tests/test_sort.py`, `tests/test_tags.py`.

## 23. A table's column widths and cuts are style rules by the column's place

**Context.** A list is drawn again page by page and row by row. A width set on each cell had to be set again for every
row added, and the page's own style sheet often sized the same cells.

**Decision.** `Portail.columns` (`columns.js`) writes one style rule per column, addressed by the column's place in
the table, for its width and for the end its text is cut at. The rules reach the table's own cells only — never a
`colspan` cell or a table nested in a cell — and a dragged width is `!important`. Whether a click fell on an ellipsis
is asked in one place, `Portail.onCutEnd`, by the table and by a page's own list alike. A grip's press and an
ellipsis' click are taken in the capture phase.

**Consequences.** Rows added later need no call. A grip or an ellipsis is never the header's click (a sort) nor the
row's (a selection); every other click stays the page's own. `save(state)` is called once per drag let go, per reset
and per cut moved, never for the first draw or a `refresh`, so a page that keeps the state writes it only when a
person changed it. Pins: `tests/test_columns.py`.

## 24. A payload is drawn by the word it carries

**Context.** A page that decides what to draw from the shapes of the arrays it is handed has to guess: whether a
few values are points or a line, and which array is the x axis.

**Decision.** `Portail.drawPayload` (`payloads.js`) reads `payload` — `table`, `series` or `scatter` — and draws that
form; it never reads a shape to decide what something is (a falling series is lines, four points are points). A
`null` is a value nobody has: a gap in a line, a point left out, `–` in a cell. An answer carrying `error` in place
of `payload` is drawn as its words. The colours are the caller's (`colour(label, classes, value)`), else eight fixed
hues then grey. The forms are those recordstream's `payload_json` writes.

**Consequences.** An app draws a new plot by answering a payload, with no drawing code of its own. A change to
recordstream's forms is a change to `payloads.js` in the same step. Pins: `tests/test_payloads.py`.
