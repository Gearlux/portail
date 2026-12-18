# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versioning is
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **`portail server install` and `portail worker install`**: Prefect's server and a worker as services of the user —
  a launchd agent on macOS, a systemd user unit on Linux — started at login and again when they end; `--print-only`
  shows the file. `runner_from(settings, pool)` and `compute_status(settings)` read `compute.yaml` (its new `store:`)
  for an app. A `file://` origin is read in place by `portail worker run` (`Cache(in_place=True)`), nothing copied.
- **Every failure of a remote job recovered and tested** (`docs/remote.md`, "When something fails"): work with a
  `key` runs once however often it is submitted (`keys/<key>.json` in the store); the cache asks an origin out of
  reach again, saying since when, for up to `origin_wait_s`; `portail worker run` ends every error, and Prefect's
  cancel, in `ended.json`; a stop not taken up within `stop_grace_s` is cancelled in Prefect.
  `tests/test_remote_failures.py` proves the rows only a real queue can, on Prefect with two workers.
- **Prefect as the queue of remote jobs** (`portail.remote.prefect_queue`), over Prefect's REST API with Prefect in
  an environment of its own: `portail pool create <pool>` makes a process work pool and its deployment,
  `portail pools` lists them with their workers online, `portail worker start --pool <pool>` checks the machine and
  starts Prefect's worker on it. `PrefectRunner` is a `Runner` whose jobs are folders in a store; a worker silent for
  `lease_s`, or a crashed run, is submitted again up to `tries`. `portail worker run` takes `--attempt` and writes
  `alive` while it runs.
- **Work on another machine: a store, a cache and `portail worker run`** (the `remote` extra). `portail.remote.store.
  Store` is a folder by `file://` or `sftp://` URL, every file written whole or not at all and a folder's named file
  last; `portail.remote.cache.Cache` keeps a worker's copy of the files a job's manifest names, fetched once from each
  root's origin, checked, pinned while held and evicted least recently used; `portail worker run <job URL>` fetches a
  job's bundle, holds its data, runs its command over the cache's copy, passes on its progress and a stop, and puts its
  result back.
- **A job whose work runs on another machine.** `Jobs.start_remote(key, title, runner, work, kind=, into=)` hands the
  work to a `portail.jobs.remote.Runner` (`submit`, `poll`, `stop`, `fetch`), follows it and fetches its result; the
  job's new `phase` says `queued`, `fetching` or `running`, its `status` stays `running` until it ended. A running one
  is a line of `Handles` (`remote_jobs.jsonl`), and `Jobs.reattach` follows it on after a restart.
- **A job's state carries `phase`,** `""` for a job that runs here.
- **A matrix shows its ends.** A table payload's `matrix.ends` (`{better, best, worst}`) tints each cell,
  marks the highest and lowest off the diagonal (▲ ▼, their row and column lit, named under the table) and each
  row's best (underlined) and worst (dotted).
- **A table's rows dragged into another order.** `drawPayload(answer, {rows: {key, order}})` draws a table's rows in
  `order` (a square matrix's columns too) and marks them; `Portail.dragRows(root, save)` hands the order a row was
  dragged into to `save(key, names)`, for the page to keep.
- **A scatter's colours stay with their classes when its points come in another order.** `value.classes` names the
  classes in the order they take their colours; the points are drawn in their order, the last on top.
- **The wheel on PyPI tells a coding agent how to use portail.** It carries the README and the docs pages as an agent
  skill, at `portail/.agents/skills/portail/` in the installed package.
- **Scatters side by side over the same axes.** `Portail.sharedByScatters([one, other])`, given to `drawPayload` as
  `shared`, draws each over the range that holds them all, a name in one colour in every one.
- **A scatter draws lines over its points and shades stretches of its x axis** (`lines`, `bands` of the payload), each
  named in the legend.
- **`Jobs.forget(id)`** takes an ended job out of the list (a page's "remove it"); a running one is a `ValueError`.
- **A light, a dark and an automatic theme** (`portail/theme.js`): a page loads it in its head with `data-app`, and
  any `.portail-theme` element's `auto` / `light` / `dark` buttons choose; the choice is kept in the browser per app
  and the theme in force is `<html data-theme>`, read by the page's own palettes. `shell.css` draws the switch and
  makes the browser's own parts light in the light theme. A page in a frame of a same-origin page with a theme follows
  that page's theme and hides its own switch.

### Fixed
- **A job whose key is long keeps its output:** its file was named by the whole key, so a key holding a long path failed
  the job with *File name too long*. Such a name is now cut and ends in a digest of the key; the others stay as they were.
- **A stop or restart on a busy machine finds its server:** the lookup of who listens on the port waits up to 30 s
  instead of 5 s. `lsof` took 7.7 s on a loaded machine; cut off, a restart said it could not look up the port and
  left the old server running.

## [0.1.0a4] — 2026-12-07

### Changed
- **The MCP server class is liquifai's**: `portail.mcp.LLMSafeMCPServer` is gone; import it from `liquifai.mcp`.
  `make_server` builds the same server as before. The `mcp` extra is now `liquifai[mcp]>=0.5.0`, which brings the
  MCP SDK.

### Added
- **A job's ending is told**: `Jobs(ended=callback)` calls `callback(job)` once for every job that ended — done,
  failed or stopped — after it is reported ended, so an app can keep its jobs' endings past a restart. A callback
  that raises is logged and changes nothing.
- **The workspaces opened before, on the page**: every workspace file an app serves is kept in
  `<state>/recent-workspaces.json` (`serving.recent_workspaces`), and `Portail.mountRecent(element)` draws them — the
  title each file gives its workspace (else the file's name), the file and when it was opened — with a field for a
  file that is not listed. A click serves that workspace
  in place of the one shown (`POST /api/open`, `Portail.open(path)`): the server launches `<name> restart <file>
  --port <its port> --background` and the tab reloads on the new server; a workspace another server shows already
  takes the tab to that server instead. The shell's minimal page shows the list for a workspace with no file
  ([docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md#the-workspaces-opened-before)).
- **The server a tab leaves is stopped or kept as the person says**: when the workspace asked for is shown by another
  server, the tab asks before it goes there — *Keep it running*, *Stop it and go* (as ⏻ stops it) or Esc to stay;
  until now the server the tab left kept running with no tab. *Remember my choice* keeps the answer for the app in
  `<state>/open-elsewhere.json` (`GET`/`POST /api/open-elsewhere`, `serving.open_elsewhere_choice`), and the list
  says a kept choice with an *Ask me again*. The open's answer carries `can_stop`; a server that runs inside another
  program is kept and nothing is asked
  ([docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md#the-workspaces-opened-before)).
- **A deleted workspace leaves the list**: `serving.forget_recent(spec, path)` takes a workspace an app deletes off
  `recent-workspaces.json` — for a folder, every workspace inside it — and, when it was served last, a bare `restart`
  serves an empty workspace. A workspace made again at a deleted one's path was listed as opened before, and served
  by a bare `restart`
  ([docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md#the-workspaces-opened-before)).
- **A new empty workspace, opened from the page**: `Portail.openEmpty()` (`POST /api/open {"empty": true}`) serves
  what a bare `<name>` serves in place of the workspace shown, through `<name> restart --empty --port <its port>
  --background`; the tab reloads on the new server
  ([docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md#the-workspaces-opened-before)).
- **`portail list`: every installed app's running servers** (`portail.cli.list_apps`, the `portail` command): an app
  names its `AppSpec` under the `portail.apps` entry points, and each is asked as its own `<name> list` asks — one
  line per server with the app's name in front, `not running` for an app with none
  ([docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md#listing)).
- **An app tells its pages that something changed**: `publish(app, name, data)` (`portail.web.pages`) sends an app's
  event down the stream every page already holds, and `Portail.onServer(name, fn)` hears it in every tab
  ([docs/architecture.md](https://github.com/Gearlux/portail/blob/main/docs/architecture.md)).
- **Tags beside a list's records** (`portail/tags.js`): `Portail.tagRow` draws a thing's tags as chips with `+ tag`
  (the tags in use offered while typing), `Portail.tagMenu` a `tags ▾` menu whose `+` and `−` write `tags has <word>`
  and `tags != <word>` into the page's filter (`Portail.tagTerms`). Both keep nothing themselves
  ([docs/query.md](https://github.com/Gearlux/portail/blob/main/docs/query.md#tags)).
- **A payload drawn by the word it carries** (`portail/payloads.js`, `Portail.drawPayload(answer, {colour})`): a
  table (columns, or a matrix with named rows and columns), lines over one axis (a bar per bin for one line of bins)
  and named points, from their JSON form. The drawing follows `payload`, never the shapes of the arrays; the colours
  are the page's to give. A series and a scatter are drawn with both axes: each named with its unit, ticked at round
  values with a grid line through each, a large or small step counted in its SI prefix (`frequency (MHz)`,
  `time (ms)`) ([docs/payloads.md](https://github.com/Gearlux/portail/blob/main/docs/payloads.md#the-axes)).
- **Slices: a filter kept under a name** (`portail.query.checked_slices`, `portail/slices.js`, `Portail.slices`): an
  app keeps `{name: filter}` in its workspace file and checks it with `checked_slices` (a blank or repeated name, or a
  filter that cannot be read, is refused naming the slice); the page draws them as chips beside its filter — a chip
  applies its slice and is lit while it is applied, `+ slice` keeps the filter applied under a name, a right-click
  renames or deletes ([docs/query.md](https://github.com/Gearlux/portail/blob/main/docs/query.md#slices)).
- **A list's sort as one control, with a random order** (`portail/sort.js`, `Portail.sort`; `portail.query.random_seed`,
  `shuffled`): an entry per key with ↓ ↑ random beside it. A sort is `[-]<key>`, or `?<seed>` for a random order:
  each item placed by a hash of the seed and its id, so the pages and a reload keep the order, and a filter keeps the
  order of what it keeps ([docs/query.md](https://github.com/Gearlux/portail/blob/main/docs/query.md#the-sort)).

### Fixed
- **`open` of a workspace already served on another port answers from that port** instead of starting a second
  server: the already-running check probed only the port the workspace would take, so a workspace moved by
  `--auto-port` was served twice.
- **A stop no longer kills a server that is still keeping its unsaved work**: `stop` and `restart` wait up to 30 s
  (was 5 s) for the server they signalled before SIGKILL. On a loaded machine a server took longer than 5 s to keep
  what it held and was killed mid-write; a server that exits sooner still ends the wait at once.
- **A server too busy to answer in a second is still found.** `list`, `stop` and `restart` left out a server that
  answered its status check late (a loaded machine) and forgot it from then on; a registered server whose port is
  still taken is now asked once more, for up to ten seconds, before it is counted gone.

## [0.1.0a3] — 2026-11-28

### Added
- **A table's columns** (`portail/columns.js`, `Portail.columns`): each column is dragged wider or narrower by the
  right edge of its header (a double-click gives it its own width back), and a value too long for its column is cut
  with an ellipsis a click moves to the other end. The page keeps the widths and the cuts where it likes.
  A list that is no table shares the cut (`Portail.cutText`, `Portail.onCutEnd`).

### Fixed
- **The scrollbars follow the page's colours** — `portail/shell.css` declares the page dark (`color-scheme`) and mixes
  every scrollbar's thumb from the page's text and background colours; they were the browser's light gray.

## [0.1.0a2] — 2026-11-27

### Added
- **The panes' layout** (`portail/layout.js`, `Portail.layout`): every pane of a page in one layout of rows and
  columns. A pane is dragged by its handle to the left, right, top or bottom of another pane, or along an edge of the
  whole layout; the border between two panes moves the room between them, and a double-click shares it evenly. A
  closed pane keeps its place, a folded one (a minimize button) keeps its place at the size of its head, and a focused
  border moves with the arrow keys. The page keeps the layout where it likes and hands it back on the next load;
  `portail.layout.checked_layout` is its shape rule on the server.

### Changed
- **portail requires the newest releases of its own dependencies** — confluid 0.5.0 (was `>=0.4.0`), liquifai
  0.4.0 (was `>=0.3.0`) and loggair 0.3.0 (was `>=0.2.0`); the suite is tested against them.

## [0.1.0a1]

The first release.

### Added
- **The seam**: an app says who it is (`AppSpec`), what it serves (a workspace implementing `Served` — a workspace
  file, or a folder with `AppSpec(workspace="folder")`) and what it does at the moments serving passes through
  (`Hooks`).
- **Serving and the lifecycle commands** on the app's own command line (`add_lifecycle_commands`): `open` (the
  default), `workspace <type>`, `stop`, `restart` and `list`, with `--port`, `--auto-port`, `--background` and
  `--browser`. A server is found by what it answers, never by its port alone; a stop signals only the processes
  listening on the ports it stops and never a program that is not the app. A restart continues a never-saved
  workspace when the app says how. A workspace can carry serving options of the app's own.
- **The page's shell** (`mount_shell`): `/api/meta`, the ⏻ and ↻ buttons, and every open page told when its server
  goes or restarts.
- **Jobs** (`portail.jobs`): background work in a thread of its own, with its count, a cooperative stop, one job
  per key, and the list a page polls.
- **The MCP server base** (`portail.mcp`, the `[mcp]` extra): an LLM-safe server whose tools talk to the running app,
  and the choice of which running server a tool reaches.
- **The filter language** a records list is searched with (`portail.query`), the app's flag words declared.
- **The structural protocols** of a records viewer (`portail.protocols`).
- **A workspace may name the page its tab opens on** — an optional `page` attribute (`?item=7`): `--browser` opens
  `http://127.0.0.1:8790/?item=7` in place of the address alone. A workspace without it opens what it always did.
- **The licence** is the PolyForm Noncommercial License 1.0.0 (`LICENSE`, `pyproject.toml`): free for personal, academic
  and other noncommercial use; commercial use needs a separate licence from the author.
