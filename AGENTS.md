# portail Mandates

Rules only. The reasons and measurements are the records of [`docs/architecture.md`](docs/architecture.md) (cited as
§N); what is built and how to use it is the [README](README.md) and the pages under `docs/`; open work is
[`TASKS.md`](TASKS.md). Workspace rules are not repeated here.

## What it is

The framework a workspace web app is built on, package `portail`: an app serves ONE object (its workspace) behind a
Flask page and is managed from the command line, and portail holds everything that does not depend on what the
workspace holds. Entry points: `portail.cli.add_lifecycle_commands` (an app's `open`, `workspace`, `stop`, `restart`,
`list`), the `portail` command (`portail list`: every installed app's running servers; `portail worker run`: one
job run on this machine; `portail worker start`, `portail pool create`, `portail pools`: Prefect as the queue; `portail server install`,
`portail worker install`: each as a service of the user),
`web.mount_shell` and `types.Types`.
Depends on liquifai, loggair, confluid, flask and pyyaml; the MCP SDK only behind the `mcp` extra; fsspec and
paramiko only behind the `remote` extra.

## Structure

| module | holds |
| --- | --- |
| `spec` | the seam: `AppSpec` (name, CLI module, default port, state folder, `"file"` or `"folder"` workspace, `Hooks`) and the `Served` protocol (`host`, `port`, `path`, `template`, `title`, `state_dir()`, `info()`; optionally `options`, `page`) |
| `errors` | `PortailError` and the serving errors |
| `serving` | discovery by identity, `app_specs` (every installed app's `AppSpec`, `portail.apps`), the registry, the workspaces opened before, stop, the port conflict, `--background`, the browser, `Server`; a workspace's folder (`workspace_folder`, `scratch_folder`) |
| `types` | `Types`: the workspace types an app and other packages ship, by entry-point group |
| `hosted` | `Hosted`: an app served under a prefix of another app's server; `HostTab`: the host's hold on one that may not be installed |
| `cli` | `Lifecycle`, `add_lifecycle_commands`, `server_line`, `list_apps`, `worker_run`, `worker_start`, `pool_create`, `pools`, `main` |
| `web` | `shell` (`/api/meta`, ⏻, ↻, the workspaces opened before, `mount_shell`), `jobs` (`mount_jobs`: the jobs' two routes), `pages` (every open page told when its server goes and what its app publishes) |
| `web/static/` | vanilla JS, no build step: `shell.js`, `server-events.js`, `layout.js`, `columns.js`, `payloads.js`, `slices.js`, `sort.js`, `tags.js`, `theme.js` (the page's theme) |
| `layout` | `checked_layout`, the layout's shape rule on the server |
| `jobs` | `Job`, `Jobs`: background work with its progress and a stop; `jobs.output` (`LoggedJobs`, `say`, `read`, `lines_in`, `teed`: what a job says, kept in a file), `jobs.history` (`History`: the ended jobs kept past a restart), `jobs.slow` (`Slow`: a slow request answered at once, followed by a job), `jobs.remote` (`Runner`, `Progress`, `Handles`: a job whose work runs on another machine) |
| `remote` | `RemoteError`; `remote.store` (`Store`: a folder by `file://` or `sftp://` URL), `remote.cache` (`Cache`: a worker's copy of what its jobs read, by manifest), `remote.worker` (`run`: one job end to end, `portail worker run`), `remote.prefect_queue` (`PrefectRunner`, `create_pool`, `pools_of`, `start_worker`, `runner_from`, `compute_status`: Prefect as the queue, over its REST API), `remote.install` (`portail server install`, `portail worker install`: launchd or systemd units of the user), `remote/flow/portail_flow.py` (the flow a worker runs, Prefect's imports only) |
| `mcp` | `make_server`, `ServerChoice`, `Target`: the MCP server base (the server class is `liquifai.mcp.LLMSafeMCPServer`) |
| `query` | the filter language, `checked_slices`, `random_seed`, `shuffled`, `ordered` |
| `protocols` | `Extent`, `Canvas`, `Recording`, `Recordings`, `Opener` |

Docs by topic: `serving.md` (the lifecycle commands), `layout.md`, `columns.md`, `payloads.md`, `jobs.md`, `mcp.md`,
`query.md` (the filter, slices, the sort, tags), `remote.md` (the store, the cache, `portail worker run`),
`architecture.md`. `tests/demo_cli.py` and `tests/demo_folder_cli.py` are the demo apps the suite uses;
`tests/sftp_server.py` is an SFTP server and `tests/fake_prefect.py` a Prefect REST API inside the test process.

## Architecture decisions

Each is a record of `docs/architecture.md`, by number.

- The seam: §1 `AppSpec`, `Served`, `Hooks`.
- Finding and stopping a server: §2 identity from the live answer · §3 a stop signals only the listening pids · §21
  `portail list` finds an app by its entry point.
- Starting one: §4 the port conflict · §5 `--background` waits for an answer · §6 the browser opens on an answer · §7
  `prepare` runs in the terminal · §11b folder workspaces and serving options · §12 strict options.
- Leaving and coming back: §8 one way out, the pages told first · §9 ⏻ and ↻ · §9a another workspace opened from the
  page · §10 a never-saved workspace continued.
- The shell: §11 relative addresses · §11a `/api/workspace` left to an app that answers it.
- The MCP server base: §13 a client of the served page · §14 the user picks the server · §15 LLM-safe schemas · §16
  the `mcp` extra.
- A records list: §17 one filter language · §22 slices, the sort and tags · §23 a table's columns · §24 a payload
  drawn by its word · §18 the viewer's protocols.
- The page: §19 jobs · §25 remote jobs · §26 the store, the cache and the worker · §27 Prefect as the queue · §28
  every failure tested · §29 services and an origin read in place · §20 the panes' layout.

## Rules

### The framework and its apps

- **portail names no app built on it** — not in code, tests or docs, this file included. An example uses the demo
  app of the tests. (`tests/test_no_private_names.py`)
- **The README, the CHANGELOG, the pages under `docs/` and the package description name neither the workspace this
  package is developed in nor its setup tool:** a reader has neither.
  (`tests/test_packaging.py::test_the_published_text_names_no_workspace_and_no_setup_tool`)
- **Every message names the app by `AppSpec.name`**, every file by the spec's state folder, every environment
  variable through `AppSpec.env` — never a literal app name (§1).
- **Hooks never raise into serving:** a hook that fails is logged and serving goes on (`serving.run_hook`;
  `tests/test_pages_told_when_leaving.py::TestServeTellsThePagesOnEveryWayOut`).
- **A release is a tag `v<version>` on `main`'s merge commit** of a PR from `dev/main`; `release.yml` publishes it.

### Serving and the lifecycle commands

Usage: [`docs/serving.md`](docs/serving.md).

- **A server is found by its IDENTITY, from the LIVE `/api/meta` answer** (`app` = the spec's name; the identity is
  its file, else `type:<template>`), never from the registry copy alone (§2).
- **A stop never signals what does not answer as the app:** the fallback of a stop compares the live identity with
  what was named; a listener that does not answer as `spec.name` is refused (`refuse_a_foreign_holder`, the one
  wording for `stop` and `restart <port>`), never SIGTERMed — with no identity to compare too (§2;
  `tests/test_stop_choice.py::TestAPortServingSomethingElseIsRefused`, `::TestAStopSignalsOnlyTheServersItStops`,
  `::TestRestartingAPortSomethingElseHolds`).
- **A registered server whose port is still taken is asked again before it is pruned** (`_BUSY_PROBE_SECONDS`): the
  one-second probe alone dropped a busy server from discovery. Never prune a registered entry on one late answer
  (§2; `tests/test_stop_choice.py::TestDiscovery`).
- **Pids come from `ss`, else `lsof`, and only for the ports stopped** — never `ps`; a lookup no tool can make is an
  error, never "nothing listens" (§3; `tests/test_pids_listening.py`,
  `tests/test_stop_choice.py::TestARealProcessThatBindsNoPortOutlivesTheStop`).
- **`portail list` finds an app only by its `portail.apps` entry point** (an `AppSpec`) and asks it through
  `serving.running_servers`, the probe `<name> list` uses; a server's line is `cli.server_line` in both. An entry point
  that does not load as an `AppSpec` is one line naming why, never a stop of the listing (§21;
  `tests/test_portail_list.py`).
- **A port names a server exactly as its workspace does;** a file or type spelled like a number wins
  (`tests/test_stop_choice.py::TestAPortNumberNamesTheServerOnIt`).
- **The port-conflict ask lives in the CLI side (`serving.resolve_port_conflict`), never in `Server`:** a saved
  workspace keeps its port (another workspace asks `[Y/n]`, a foreign program is `serve()`'s located error); a type
  workspace takes the next free port unless `--port` names it; a busy port is never registered (§4;
  `tests/test_auto_port.py`).
- **`--background`: the conflict settles before the fork, the child's argv is REBUILT, it runs from `neutral_cwd()`,
  the parent returns only on an answer; a workspace already answering starts no child** (§5;
  `tests/test_background.py`, `tests/test_browser_open.py::TestABackgroundStartWhileTheSameWorkspaceRuns`).
- **A workspace's `page` is read by `open_browser` alone** (`serving.page_of`): never registered, never in `info()`,
  never handed to a `--background` child or a restart
  (`tests/test_browser_open.py::TestAWorkspaceThatNamesItsPage`).
- **The browser opens only on an ANSWER;** `--browser` defaults `new` (serving) / `never` (restart) (§6;
  `tests/test_browser_open.py`).
- **`Hooks.prepare` runs in the terminal before `register_server`** (a `-b` child is handed `spec.env("prepared")`);
  `Hooks.starting` before the app answers (§7; `tests/test_background.py::TestWhatTheChildIsAskedToDo`).
- **One way out:** SIGTERM / SIGHUP take Ctrl+C's path; the `finally` tells the pages FIRST, then `Hooks.leaving`;
  never a second shutdown path (§8; `tests/test_pages_told_when_leaving.py::TestServeTellsThePagesOnEveryWayOut`).
- **Every page hears `leaving`** through ONE shared worker per server (dedicated-worker fallback); `why=restart` only
  when the workspace comes back on the same host and port (§8; `tests/test_pages_told_when_leaving.py`).
- **⏻ is SIGTERM to itself, ↻ is `<name> restart <port> --background` launched** — each after its answer is sent, both
  refused unless `serve()` holds the handler (`_ends_on_sigterm`) (§9; `tests/test_exit.py`,
  `tests/test_restart_button.py`).
- **Opening another workspace from the page is `<name> restart <path> --port <this port> --background` launched**
  (`POST /api/open`), never a swap inside the running process; a workspace another server shows answers that
  server's address and launches nothing. A new empty workspace is `<name> restart --empty --port <this port>
  --background` (`{"empty": true}`), never a never-saved one continued. Every workspace FILE served is listed by
  `remember` in `recent-workspaces.json`; `Portail.mountRecent` draws the list and keeps nothing (§9a;
  `tests/test_recent_workspaces.py`). A workspace is named by the title its file gives it (`serving.workspace_title`,
  the file read tag-blind by `workspace_fields`, never built), else by its file's name (`Portail.workspaceName`) — in
  the list, the wait after a click and the question before going elsewhere (`::TestTheRoutes`, `::TestThePagePart`).
  A workspace an app deletes is taken off it with `forget_recent`, never only left out while it is gone, and is no
  longer the workspace served last (`::TestAWorkspaceDeleted`).
- **The server a tab leaves for the one that shows a file is stopped only on the person's answer:** the open's answer
  carries `can_stop`; the page asks keep / stop / Esc, unless a choice is kept in `<state>/open-elsewhere.json`
  (`api/open-elsewhere`: `stop` | `keep` | `ask`) — on the server, never in the browser (each port is its own
  origin). A server that cannot end itself is kept without asking (§9a;
  `tests/test_recent_workspaces.py::TestLeavingForTheServerThatShowsIt`, `::TestTheKeptChoice`).
- **A never-saved workspace is continued only through `Hooks.continued`;** the record is written by the process that
  binds; an emptied head ends the walk; a saved workspace's port is never taken by a stopped one unless `--port` names
  it (§10; `tests/test_continue_unsaved.py`).
- **"Is this a workspace on disk" is asked in ONE place** (`Lifecycle.is_workspace`: a file, or a folder for
  `AppSpec(workspace="folder")`) — never `Path.is_file()` in a command. Nothing is read from a folder workspace before
  it is served. A workspace's `options` ride into a `--background` child (`serving.background_command`) and a restart
  (the named ones, else the running server's); an app without options gets the argv of one that has none (§11b;
  `tests/test_folder_workspace.py`).
- **An undeclared option is refused:** an app's CLI is `LiquifyApp(strict_flags=True)`, and so is portail's own (§12;
  `tests/test_cli.py::TestAnUnknownOptionIsRefused`).

### A workspace's types and folder

- **A workspace type is found in ONE way** (`types.Types(group, own)`): `<type>.yaml` beside `<type>/`, the app's own
  folder first, then each package's under the entry-point group in name order; an entry that does not load is logged
  and skipped, the entry points read once per `Types` (`tests/test_types.py`).
- **A workspace's folder is `<file>.d` beside its file, else its scratch folder** (`serving.workspace_folder`,
  `scratch_folder`): made on the way, never raising (`tests/test_workspace_folder.py`).

### The page's shell

- **The shell adds `/api/workspace` only when the app routes none;** `/api/meta` is always the shell's (§11a;
  `tests/test_folder_workspace.py::TestAnAppsOwnWorkspaceRoute`).
- **Every address the page uses is RELATIVE;** the shell's files live under `/portail/` (§11;
  `tests/test_shell.py::TestEveryAddressIsRelative`).

### The panes' layout

Usage: [`docs/layout.md`](docs/layout.md); every rule here is §20.

- **One tree of rows and columns holds every pane** (`Portail.layout`): a node is `pane`, `row` or `column` with an
  optional `share` (room beside its siblings, never pixels); a pane is named once. `portail.layout.checked_layout` and
  `layout.js`'s `parsed` are the ONE shape rule written twice — a change to one is a change to both; a saved tree that
  is no layout draws the default (`tests/test_layout.py::TestTheLayoutRuleOnTheServer`,
  `::TestTheFirstLayout::test_a_saved_layout_that_is_no_layout_draws_the_default`).
- **A drop wraps its target** in a split of the drop's direction, the two sharing the target's room, then the tree is
  put in its one form (a split of one child is that child; a split inside one of its own direction joins it, each child
  keeping its room). The zone is the target's edge nearest the pointer; within `EDGE_PX` of the whole layout's edge
  the target is the whole layout (`tests/test_layout.py::TestADrop`, `::TestTheLayoutsOwnEdges`).
- **The page's own elements are moved, never built again, and only when their place changed** — an open or a close
  moves nothing (an element taken out of the document and back loses its scroll). A pane outside the layout's own
  containers is left where the page put it
  (`::test_the_moved_pane_is_the_same_element_and_keeps_what_it_holds`, `tests/test_layout.py::TestClosedPanes`).
- **A press under 4 px is the handle's own click;** a drag swallows the click after it. `save(tree)` is called once
  per drop, once per border let go and once per arrow key on a focused border — never for the first layout, an `add`,
  an open, a close or a fold (`::test_a_press_that_barely_moves_is_a_click`, `tests/test_layout.py::TestTheBorders`).
- **A pane not `shown` is not displayed and keeps its leaf** (the layout sets `display: none` and takes it back); a
  `folded` one takes its own size (`flex: 0 0 auto`), a split of folded panes too, and a border moves room only
  between the OPEN panes around it. Only the room the shares divide moves: a pane's padding and border are its own
  (`mover`), and every pane is `border-box` (`tests/test_layout.py::TestFoldedPanes`,
  `::test_a_pane_not_shown_takes_no_room_even_with_padding`,
  `::test_a_border_follows_the_pointer_beside_panes_with_padding`).

### A records list: columns, payloads, the filter, slices, the sort, tags

Usage: [`docs/columns.md`](docs/columns.md), [`docs/payloads.md`](docs/payloads.md),
[`docs/query.md`](docs/query.md).

- **A page piece keeps nothing itself** (`Portail.slices`, `Portail.sort`, `Portail.tagRow`, `Portail.tagMenu`,
  `Portail.columns`): the page hands it what it reads, its apply and its save, and the piece never holds a second
  filter, sort or width state (§22, §23; `tests/test_slices.py`, `tests/test_sort.py`, `tests/test_tags.py`,
  `tests/test_columns.py`).
- **The filter language has no flags of its own:** an app declares its flag words (`flag_pairs`) mapped to state keys
  (§17; `tests/test_query.py`).
- **A slice is a filter kept under a name, checked by ONE rule** (`query.checked_slices`): a blank or repeated name,
  or a filter `parse` cannot read (read without the app's flags and aliases), is refused naming the slice; the order
  given is the chips' order. A chip is lit while the filter applied is its own; its handlers are SET on the element,
  never added (§22; `tests/test_query.py::TestASliceIsANamedFilter`, `tests/test_slices.py`).
- **A list's sort is ONE spelling, and a random order is a seed:** `[-]<key>` (no key: the list's own order), or
  `?<seed>` — `query.random_seed` reads it (a seed that is no whole number is a `QueryError`), `query.shuffled` places
  each item by a hash of the seed and its id, never its position. `Portail.sortOf` / `sortText` read and write the
  spelling; random is the word, never a glyph (§22; `tests/test_query.py::TestARandomSort`, `tests/test_sort.py`).
- **A list is put in its sort's order by ONE rule** (`query.ordered(items, sort, value, key)`), never an app's own:
  missing or empty last whichever the direction, a list by its first value, numbers (`numeric`: `"12"` and `True`
  too) before texts whichever the direction, texts case ignored, equal values in the list's order
  (`tests/test_ordered.py`).
- **The tags menu WRITES the filter, by one rule** (`Portail.tagTerms(filter, word, how, key)`): `+` adds the word to
  the one `<key> has a, b` term (ANY of them), `−` writes `<key> != word`, a lit sign takes the word out, a word is
  never in both, every other term is kept in its place. A menu made again on the same button closes the one open
  (§22; `tests/test_tags.py`).
- **Column widths and cuts are style rules by a column's place**, so rows added later need no call; they reach the
  table's own cells only, never a `colspan` cell or a nested table; a dragged width is `!important`, over the page's
  own style (§23; `tests/test_columns.py::TestWhatTheRulesReach`).
- **Whether a click is on an ellipsis is asked in ONE place** (`Portail.onCutEnd`), by the table and by a page's own
  list alike (`tests/test_columns.py::TestAListThatIsNoTable`).
- **A grip's press and an ellipsis' click are taken in the capture phase:** neither is the header's click nor the
  row's; any other click is the page's own. `save(state)` is called once per drag let go, per reset and per cut
  moved — never for the first draw or a `refresh` (`tests/test_columns.py`).
- **A payload is drawn by the word it carries** (`Portail.drawPayload`): `payload` is `table`, `series` or
  `scatter`, and the drawing never reads the shape of an array to decide what it is. A `null` is a gap, a left-out
  point or `–`; an `error` is drawn as its words. The colours are the caller's to give (`colour(label, classes,
  value)`), else eight fixed hues then grey. The forms are recordstream's `payload_json`; a change there is a change
  here (§24; `tests/test_payloads.py`).
- **The protocols are structural** (`typing.Protocol`): a domain implements them without importing portail (§18;
  `tests/test_protocols.py`).

### Jobs and the MCP server base

Usage: [`docs/jobs.md`](docs/jobs.md), [`docs/mcp.md`](docs/mcp.md).

- **A job is stopped only by its own work:** `Jobs.stop` sets a flag and answers; `stopped` is set by a work that
  READ the flag (`stop_asked`) or was thrown out by `check_stop()` — never by the stop itself, never by
  interrupting an op. One job per key; a second start answers the running one. `Jobs.forget` takes out only an
  ended job. `portail.jobs` imports no Flask and mounts no route (§19; `tests/test_jobs.py`).
- **An app hosted in another app's server is a `Hosted`** (`portail.hosted`), never a mount of the app's own: the
  prefix stripped and carried in `SCRIPT_NAME`, its workspace file in the host's folder (`FILE`, one per type),
  opened on first use, every refusal the host's error class and a 404 in its words. The app says only `_open`,
  `_leave` and `_forget`. A host whose hosted app is optional holds it in a `HostTab`, made once the package is
  found (`tests/test_hosted.py`).
- **A server loads Arrow on its own thread before it answers** (`Server.serve`, `_claim_arrow`): Arrow's allocator
  binds to the thread that first loads it, and a request thread is short-lived. An app never claims it itself;
  Arrow missing is no error (`tests/test_arrow_claimed.py`).
- **The jobs' routes are portail's, the same in every app:** an app mounts `web.mount_jobs(app, jobs)` — `GET
  api/jobs` → `{jobs}`, `DELETE api/jobs/<id>` → `{job}`, a 404 `{error}` for an id nobody has — and never writes its
  own; a page, a host and a list of every app's jobs ask them alike (`tests/test_jobs_routes.py`).
- **A job's output, its history and a slow answer are written once, here** (`jobs.output`, `jobs.history`,
  `jobs.slow`), never an app's own: a job of `LoggedJobs` keeps what it says and how it ended in the file `log`
  names; `History` keeps an ended job's line and drops its output with it; `Slow` runs one work per key and answers
  within `WAIT_S` or names the job that follows it (`tests/test_job_output.py`, `tests/test_job_history.py`,
  `tests/test_slow.py`).
- **A remote job is a job of `Jobs`** (`Jobs.start_remote`, `portail.jobs.remote`): started through `start`, its
  `status` and `running` as a local job's, where its run stands in `phase`; stopped when the RUNNER says the run
  stopped, never ended by a runner out of reach; kept as a line of `Handles` while it runs, and followed on from it by
  `Jobs.reattach` after a restart, never submitted again (§25; `tests/test_remote_jobs.py`).
- **Work on another machine moves folders through a `Store`, and a worker reads its data from a `Cache`**
  (`portail.remote`, §26): a file is written under a temporary name and renamed, a folder's named file last, a
  folder fetched into staging; an SFTP host only by a known key, never added on sight. `portail worker run` starts
  the command only once every file of the manifest is present and checked, puts the result back only on exit 0, and
  writes `ended.json` last; fsspec and paramiko are imported only when a store is used (`tests/test_remote_store.py`,
  `tests/test_remote_cache.py`, `tests/test_worker_run.py`).
- **Prefect is the queue, reached ONLY by its REST API** (`portail.remote.prefect_queue`, §27): nothing in portail
  imports Prefect but the flow file `remote/flow/portail_flow.py`, which runs in Prefect's own environment and imports
  nothing of portail. A job's state is its folder in the store (`run.json`, `alive`, `progress.json`, `ended.json`);
  a lease is judged by `alive` CHANGING by the server's clock, never by comparing two clocks; a lost or crashed run is
  submitted again up to `tries`, and a given-up attempt puts nothing back (`tests/test_prefect_queue.py`,
  `tests/test_prefect_real.py`).
- **Every row of `docs/remote.md`'s failure table has its test** (§28): a recovery is changed only with its row's
  test. `portail worker run` never ends without `ended.json`, whatever the error; work with a `key` runs once
  (`keys/<key>.json`); an origin out of reach is asked again for `origin_wait_s`, this machine's full disk never
  (`tests/test_remote_failures.py`, slow, on a real Prefect).
- **The server and a worker are installed only as services of the user running the command** (§29;
  `portail.remote.install`): launchd on macOS, systemd `--user` on Linux, every command by its full path; Windows is
  refused in words. An app reads `compute.yaml` only through `runner_from` and `compute_status`, and a `file://`
  origin is read in place unless the settings say `in_place: false` (`tests/test_remote_install.py`,
  `tests/test_remote_cache.py::TestAnOriginOnThisMachine`).
- **The MCP server is a CLIENT of the served page:** every tool answers in-band and never raises, never starts the
  app, and the process always starts. The user picks the server — `port`, else the SDK's `Resolve`/`Elicit` question,
  never the context's own `elicit()`; an "always" answer is kept per client name in
  `spec.state_dir() / "mcp-clients.json"` (§13, §14; `tests/test_mcp.py`).
- **`mcp` is the `[mcp]` extra:** only `portail/mcp.py` imports the SDK, nothing in portail imports `portail.mcp`,
  and nothing imports `anthropic` / `pydantic_ai` (§16; `tests/test_llm_free.py`).

## Standing user rulings

- Each release raises every workspace floor to the newest release and runs the suite there, and a dependent's next
  release raises its `portail>=` the same way.
- Each app keeps its slices as `{name: filter}` in its own workspace file; portail checks and draws them.
- The sort control is one entry per property with up / down / random beside it, one implementation shared by every
  app.
- Tags are drawn by a row on the thing and a menu that writes the filter.

## Working on it

- **The suite never reaches a live server:** every request of the lifecycle goes through `serving._urlopen`, which
  `conftest._no_live_http` closes; a test that needs HTTP opens it itself. It reads the default port free
  (`conftest._the_default_port_reads_free`) and never opens a real tab (`conftest.browser_opens`).
- **Real processes in tests run on free ports with their own HOME** — never a port of the operator's, never a stop of
  a process the test did not start.
- **The page pieces are proven in chromium** (`tests/browsers.py`, playwright in the `dev` extra): behaviour that
  lives in a script under `web/static/` is tested in a page, never by reading the script.
- **The fast run leaves out `slow`** (`addopts = "--cov-branch -m 'not slow'"`).
- **Prefect is never installed in portail's environment:** `tests/test_prefect_real.py` and
  `tests/test_remote_failures.py` run only where `PORTAIL_TEST_PREFECT` names the `prefect` command of an environment
  of its own.
- **An entry-point change needs a reinstall:** `uv pip install -e ./portail --no-deps` after touching
  `[project.scripts]` or an entry-point table.
