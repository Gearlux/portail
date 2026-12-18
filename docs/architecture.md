# portail — architecture

Decision records, each Context → Decision → Consequences → Example → What you may change: serving, the lifecycle
commands and the page's shell (§1-12, §21), the MCP server base (§13-16), the filter language (§17), the viewer's
protocols (§18), jobs (§19, remote ones §25), the panes' layout (§20) and the pieces of a records list (§22-24).

## 1. One seam: `AppSpec`, `Served`, `Hooks`

**Context.** The lifecycle of a workspace web app — serve, find again, stop, restart, tell its pages — is the same
for every app; what the workspace holds is not.

**Decision.** An app hands portail an `AppSpec` (its name, CLI module, default address, state folder, hooks) and a
workspace implementing `Served` (`host`, `port`, `path`, `template`, `title`, `state_dir()`, `info()`). Every message
says `spec.name`, every file lives in `spec.state_dir()`, every environment variable is `spec.env(word)`.

**Consequences.** portail imports nothing of an app (`tests/test_no_private_names.py`); the suite proves the seam on
a demo app of its own (`tests/demo_cli.py`).

**Example.**

```python
SPEC = AppSpec(name="demoapp", cli_module="demoapp.cli", default_port=8710, hooks=Hooks(leaving=keep_the_work))
add_lifecycle_commands(app, SPEC, open_file=open_file, open_empty=DemoWorkspace)
```

**What you may change.** Add an optional field to `AppSpec` or a hook to `Hooks`, each with a default that changes
nothing for an app that does not set it. Do not write an app's name, file or variable as a literal.

## 2. A server is found by its identity, from its LIVE answer

**Context.** A port says nothing about what serves it. Measured on an app with this lifecycle: a stop of a type that
was not running fell back to that type's default port and stopped a server serving another workspace file, reporting
a line that named no workspace.

**Decision.**

- `/api/meta` answers `{"app": spec.name, "title", "workspace": served.info(), "pid"}`. A server is the app's when
  `app` is its name (`serving.app_at`); its identity is its file, else `type:<template>`, read from the LIVE answer.
  The registry (`<state>/servers/<port>.json`, written around serving) only says where to ask.
- A fallback stop of a port compares identities; a listener that does not answer as the app is refused, never
  signalled.
- A REGISTERED port that is still taken (`port_in_use`) and gives no answer in a second is asked once more, for up to
  `_BUSY_PROBE_SECONDS` (10 s), and is pruned only when that ask too gets no answer as the app. Measured: a server on
  a machine running a test suite on eight workers answered later than the one-second probe; discovery left it out,
  pruned its entry, and a stop never said where its unsaved work was kept. A port nothing listens on is pruned at
  once, and an unregistered candidate (the default port) is never asked twice.

**Consequences.** A server too wedged to answer its status check is refused like a foreign program, and is ended with
`kill`. Pins: `tests/test_stop_choice.py`, `::TestDiscovery` for the second ask.

**Example.**

```text
GET /api/meta -> {"app": "demoapp", "title": "mine", "workspace": {"path": "/work/mine.yaml", …}, "pid": 4711}
demoapp stop 8710      # stops it: the live answer says demoapp
demoapp stop 5000      # refused: what listens on 5000 does not answer as demoapp
```

**What you may change.** The probe's waits. Do not bring back an identity-less SIGTERM to cover a wedged server, do
not trust the registry copy for an identity, and do not prune a registered entry on one late answer.

## 3. A stop signals only the pids LISTENING on the ports it stops

**Context.** Measured: a stop that believed it ended the last server swept every process of the app's MCP server
found by command line — the user's other sessions lost their tools. And a hung `lsof` read as "nothing listens"
reported a running server as stopped.

**Decision.** `pids_listening` asks `ss` first and `lsof` as the fallback; neither answering is an error, never an
empty port. `stop_port` sends SIGTERM to those pids and SIGKILL after `_STOP_WAIT_SECONDS` (30 s), polling every
0.2 s. Nothing is ever found by `ps`. The wait is 30 s because 5 s was too short: measured on a machine with a load
average of 28 on 12 cores, a restart SIGKILLed a server that was still keeping its unsaved work on the way out. Each
lookup may take `_LOOKUP_SECONDS` (30 s) for the same reason: `lsof` walks every process's open files, and on a busy
machine one took 7.7 s — cut off at 5 s, a restart could not look up the port and left the old server running.

**Consequences.** A process that binds no port outlives every stop; its life is whoever started it. Only a server
that ignores SIGTERM pays the full wait, and only a hung lookup the full 30 s before it is said. Pins: `tests/test_pids_listening.py`,
`tests/test_stop_choice.py::TestAStopSignalsOnlyTheServersItStops`, `::TestTheSignalsAStopSends`.

**Example.**

```python
pids = pids_listening(8710)    # from `ss`, else `lsof`; raises when neither can say
stop_port("demoapp", 8710)     # SIGTERM to those pids, SIGKILL only after 30 s without an exit
```

**What you may change.** The wait, and another tool that lists a port's listeners. Do not find a process by its
command line, and do not read a failed lookup as a free port.

## 4. A new workspace finds its own port, a saved one does not

**Context.** A second workspace started on a port the first one serves silently got the first one's URL. A type
workspace is a new workspace each time, while a saved file's port is what other commands talk to.

**Decision.** `resolve_port_conflict`: the same saved workspace keeps the already-running report; another workspace
asks `[Y/n]` (no terminal: refuse, naming `--auto-port`); a program that is not the app is left to `Server.serve`'s
located `PortInUseError`. `workspace <type>` turns `--auto-port` on unless `--port` names the port: it then takes the
next free port whoever holds the default. The ask lives in the CLI side, never in `Server`.

**Consequences.** The suite reads the default port free (`conftest._the_default_port_reads_free`), so a machine's own
listener never decides a test. Pins: `tests/test_auto_port.py`.

**Example.**

```text
demoapp workspace classification              # 8710 is taken -> serves on 8711
demoapp workspace classification --port 8710  # 8710 is taken by another workspace -> asks [Y/n]
demoapp open mine.yaml                        # mine.yaml already answers on its port -> reports it, starts nothing
```

**What you may change.** The words of the ask. Do not move the ask into `Server`, and do not register a busy port.

## 5. Serving detached waits for an answer

**Context.** A detached process that died on a bad workspace left a prompt, no server, and nothing said; a child
started while the same workspace already answered printed `serving … background pid N` for a child that had exited.

**Decision.**

- The port conflict (§4) settles BEFORE the fork, in the terminal.
- The child's argv is REBUILT (`python -m <spec.cli_module> open|workspace … --port N --browser never`), never
  replayed from `sys.argv`.
- The child runs from `neutral_cwd()`: a mono-repo checkout shadows installed packages when a child runs from it.
- The parent returns once `/api/meta` answers, raises with the child's last output when it dies first, and says
  "still starting" after 30 s. A workspace already answering starts no child.

**Consequences.** Pins: `tests/test_background.py`, `tests/test_browser_open.py`.

**Example.**

```text
demoapp open mine.yaml --background
  -> child: python -m demoapp.cli open /work/mine.yaml --port 8710 --browser never   (cwd: neutral_cwd())
  -> the prompt returns when http://127.0.0.1:8710/api/meta answers
```

**What you may change.** The wait before "still starting". Do not replay `sys.argv`, and do not report a start
before an answer.

## 6. The browser opens on an ANSWER

**Context.** A tab opened before werkzeug binds shows the browser's "cannot connect" page; a restart that opened a tab
each time left one more per edit.

**Decision.** `--browser new` (default of the serving commands) opens a tab only on a server THIS command started,
from a thread (`<name>-browser`) that asks `/api/meta` until it answers, ended and joined when serving returns.
`always` also opens the already-running report's server; `restart` defaults to `never`. A background start's terminal
opens the tab; the child gets `--browser never`.

**Consequences.** The suite records every address instead of opening it (`conftest.browser_opens`). Pins:
`tests/test_browser_open.py`.

**Example.**

```text
demoapp open mine.yaml                    # a tab, once the server answers
demoapp open mine.yaml --browser always   # already running: a tab on the running server
demoapp restart mine.yaml                 # no tab: the open tabs are told and reload (§8)
```

**What you may change.** The defaults per command. Do not open a tab before an answer.

## 7. `prepare` runs in the terminal, before the registry

**Context.** Measured: a `list` during an 8 s page build pruned the registry entry of the server still building, and
that server was invisible to `list`, `stop` and the MCP tools from then on; a check run in a background child spoke
where nobody read.

**Decision.** `Hooks.prepare` runs in `serve_workspace` before `register_server` — for `--background` in the terminal,
and the child is handed `spec.env("prepared")` so it does not run it again. `Hooks.starting` runs in the serving
process before the app answers. A port already taken prepares nothing.

**Consequences.** Slow work before serving belongs in `prepare`, where the person reads what it says; a registered
server is one that is about to answer. Pins: `tests/test_background.py::TestWhatTheChildIsAskedToDo`.

**Example.**

```python
SPEC = AppSpec(name="demoapp", cli_module="demoapp.cli", hooks=Hooks(prepare=build_the_page, starting=load_models))
# demoapp open mine.yaml -b: build_the_page runs in the terminal, load_models in the child before it answers
```

**What you may change.** What the hooks are handed. Do not register a server before `prepare` returned.

## 8. One way out — and the pages are told first

**Context.** A stop left every tab looking alive until a click failed, and SIGTERM and SIGHUP ended the process at
once, losing unsaved work.

**Decision.**

- `Server.serve` (on the main thread) maps SIGTERM and SIGHUP to Ctrl+C's way out. Its `finally` calls
  `tell_pages_leaving` FIRST — `leaving {why, pid, kept_in, kept_until}` down every `/api/events` stream, at most a
  second, never raising — then `Hooks.leaving`.
- `why` is `exit` unless `<name> restart` POSTed `/api/leaving {"why": "restart"}` before its SIGTERM, and only when
  the workspace comes back on the same host and port.
- The page listens through ONE shared worker per server: a browser allows six HTTP/1.1 connections per server for ALL
  tabs. It falls back to a dedicated worker when the shared one never opened while the page's own request answers (an
  embedded browser pane keeps shared workers off the network). A drop with no word shows "not answering" after three
  seconds, hidden when the stream answers again.
- The same stream carries an APP's own word: `publish(app, name, data)` (`portail.web.pages`) sends `event: app`
  `{name, data}` to every open page, and the shell hands `data` to every `Portail.onServer(name, fn)`. The worker
  keeps none of it for a tab that connects later: an event says something changed, never what a page must hold, so a
  page that missed one reads the state again.

**Consequences.** A `kill -9` cannot tell anything. Pins: `tests/test_pages_told_when_leaving.py`,
`tests/test_app_events.py`.

**Example.**

```python
publish(app, "records-changed", {"count": 12})          # the server, after a change
```

```js
Portail.onServer("records-changed", () => reloadList());   // every open page reads the state again
```

**What you may change.** What `leaving` carries, and the page's words. Do not add a second shutdown path (an
`os._exit`, a socket close), and do not send state a page must hold as an event.

## 9. ⏻ is the stop's own signal; ↻ is the restart command, launched

**Context.** A second shutdown path would skip what the one way out does (§8); a restart logic of the page's own
would drift from the command line's.

**Decision.**

- `POST /api/exit` answers `Server.exiting()` FIRST, then `call_on_close(stop_serving)` sends this process SIGTERM.
- `POST /api/restart` answers `restarting()` (`{pid, log}`), then launches `python -m <cli_module> restart <port>
  --background` in a session of its own, from `neutral_cwd()`, its output in `<name>-restart.log`.
- Both are refused (400) unless `serve` holds the signal handler (`_ends_on_sigterm`): a server inside another
  program is never signalled.
- The page asks only before losing a SAVED workspace's changes, replaces itself BEFORE `window.close()` (Chromium
  refuses to close a tab with history), and after ↻ polls `/api/meta` until its `pid` changes.

**Consequences.** The buttons do exactly what `stop` and `restart` do. Pins: `tests/test_exit.py`,
`tests/test_restart_button.py` (each with a real child process).

**Example.**

```text
POST /api/restart -> {"pid": 4711, "log": "…/demoapp-restart.log"}
  then: python -m demoapp.cli restart 8710 --background     (the page polls /api/meta until pid != 4711)
```

**What you may change.** What the page asks and shows. Do not end or restart the process in the route itself.

## 9a. Opening another workspace from the page is the restart command too

**Context.** A person who starts an app with nothing named has to remember where their workspace files are and type
one. A page that swapped the served object inside the running process would be a second way to open a workspace,
apart from the command line's (its checks, its options, its registry entry).

**Decision.**

- Every workspace FILE served is listed in `<state>/recent-workspaces.json` (`remember` → `record_recent`: path and
  time, twenty kept, a file once; `recent_workspaces` leaves out what is gone). `GET /api/recent` answers the list.
- An app that deletes a workspace takes it off the list (`forget_recent(spec, path)`: the file, or every workspace
  inside a folder). Leaving out what is gone only HIDES an entry while it is gone: a project deleted and made again
  under its name was listed with the deleted one's time, never having been opened. The workspace served last is
  forgotten the same way (`<state>/last-workspace` removed, so a bare restart serves an empty workspace): it named the
  deleted file, and a bare restart served the new project made at its path.
- `POST /api/open {path}` answers `Server.opening(path)` FIRST, then launches `python -m <cli_module> restart <path>
  --port <this port> --background` through the launcher ↻ uses (`_launch_restart`, §9).
- A path that is not whole, names nothing, or is the workspace shown is refused. A workspace another server already
  shows answers that server's `url` and launches nothing, so one file is never served twice.
- The tab that goes to that server leaves its own with no tab — measured: a person who started the app, opened a file
  another server showed and pressed ⏻ there stopped THAT server, and the one they started kept running. So the answer
  says whether this server can end itself (`can_stop`, `_ends_on_sigterm`), and the page asks: keep it running (the
  default, as before), stop it (⏻'s `api/exit`) and go, or stay (Esc). "Remember my choice" keeps the answer per app
  in `<state>/open-elsewhere.json` (`GET`/`POST /api/open-elsewhere`, `stop` | `keep` | `ask`): a kept choice is
  followed without asking, and `Portail.mountRecent` says it under the list with an "Ask me again". It is kept on the
  server, not in the browser: each port is an origin of its own, so a browser's storage on one is not seen on
  another. A server that cannot end itself is kept and nothing is asked.
- `POST /api/open {"empty": true}` answers `Server.opening_empty()` FIRST, then launches `python -m <cli_module>
  restart --empty --port <this port> --background`: the restart stops the server on that port and serves
  `open_empty()` there — a NEW empty workspace, what a bare `<name>` serves. A never-saved workspace it stops keeps its
  work as every stop keeps it (§10); it is not the one served. A path asked with it, or a target named with
  `--empty`, is refused.
- `Portail.mountRecent` draws the list and keeps nothing; `Portail.open(path)` and `Portail.openEmpty()` ask first, as
  ⏻ and ↻ do; the page decides where they are shown.

**Consequences.** A file that exists but is no workspace is found only by the launched command: the server stays, and
the page names the restart's log after its wait. Pins: `tests/test_recent_workspaces.py` (one with a real child
process).

**Example.**

```text
POST /api/open {"path": "/work/other.yaml"}
  -> python -m demoapp.cli restart /work/other.yaml --port 8710 --background
POST /api/open {"path": "/work/shown-on-8712.yaml"}  -> {"url": "http://127.0.0.1:8712/", "can_stop": true}
  page: "Stop this demoapp (port 8710) when you go there?"  [Keep it running] [Stop it and go]  ☐ Remember my choice
POST /api/open {"empty": true}
  -> python -m demoapp.cli restart --empty --port 8710 --background
```

**What you may change.** How many files are kept, where the page shows the list, and the question's words. Do not swap
the served object inside the running process, and do not stop the server a tab leaves without the person's answer.

## 10. A restart continues a never-saved workspace — when the app says how

**Context.** Measured on an app with this lifecycle: a restart of a never-saved workspace came back EMPTY in a new
temp folder, and the next start removed the old folder with the person's work in it.

**Decision.** With `Hooks.continued`, a restart that names a never-saved workspace — bare (the last served was one),
by its port, or by the type of the one running or served last — continues it in its own folder.

- The serving process records it (`unsaved-workspaces.json`, most recent first, only when it binds).
- `last_unsaved` walks past untouched stopped ones (`Hooks.holds_work`) and gives up when the head's folder is gone or
  EMPTIED: a Save moved it, and an older one is not "the one served last".
- A running one is stopped first (it keeps its work on its way out). A stopped one is refused when a SAVED workspace
  serves its old port. `--port` moving it stops what serves the destination, and a foreign holder there is refused
  before anything stops.
- `--background` hands the folder down in `spec.env("continue_folder")`, popped by the first start reading it.
- A stop says where the work is and which restart continues it; a fresh start warns once and starts.

**Consequences.** Without the hook nothing is recorded, kept or continued. What the folder holds, and the refusal of a
document the app cannot load, are the app's (`serving.continue_command` names the restart that reaches it). Pins:
`tests/test_continue_unsaved.py`.

**Example.**

```python
def continued(folder: Path, template: str) -> Served:      # the app loads what its `leaving` hook kept there
    return open_document(folder / "document.yaml")

SPEC = AppSpec(name="demoapp", cli_module="demoapp.cli",
               hooks=Hooks(leaving=keep_the_work, holds_work=has_document, continued=continued))
# demoapp workspace classification … Ctrl+C … demoapp restart   -> the same folder, the work in it
```

**What you may change.** How many unsaved workspaces are recorded, and the words of the stop. Do not continue a
workspace without the hook, and do not let a stopped workspace take a saved one's port unless `--port` names it.

## 11. Every address the page uses is relative

**Context.** A path proxy serves an app under a prefix (`/proxy/8710/`); an absolute `/api/meta` leaves it.

**Decision.** The shell's files are served under `/portail/` (never an app's `/static`), and `shell.js` resolves every
address against its own location, one level up; the worker gets the stream's address from the page.

**Consequences.** An app's own page must ask relatively too, or it works only at the root. Pins:
`tests/test_shell.py::TestEveryAddressIsRelative`.

**Example.**

```text
page at  https://host/proxy/8710/          shell at  https://host/proxy/8710/portail/shell.js
shell asks   ../api/meta   ->   https://host/proxy/8710/api/meta        (never https://host/api/meta)
```

**What you may change.** The folder the shell is served under, with `shell.js`'s "one level up" in the same change.
Do not write an address that starts with `/`.

## 11a. The shell leaves `/api/workspace` to an app that answers it

**Context.** An app whose own page already joins through `GET /api/workspace` — with another answer than
`Served.info()` — could not mount the shell: two routes, one address.

**Decision.** `mount_shell` adds its `/api/workspace` only when the app routes none (the rule it has for `/`): mount
the shell AFTER the app's own routes. `/api/meta` stays the shell's — the app's identity (§2) is never the app's to
answer.

**Consequences.** Such an app's ⏻ / ↻ question about unsaved changes reads the app's own answer; it carries `path`
and `dirty` there if it wants the question. Pins: `tests/test_folder_workspace.py::TestAnAppsOwnWorkspaceRoute`.

**Example.**

```python
@app.get("/api/workspace")
def workspace():                       # the app's own answer
    return {"path": served.path, "dirty": served.dirty, "files": names()}

mount_shell(app, server)               # after the app's routes: adds /api/meta, leaves /api/workspace alone
```

**What you may change.** Which other shell routes yield to an app's own. Never `/api/meta`.

## 11b. A workspace may be a folder, and may carry serving options

**Context.** Measured with an app that serves a folder of files: `open <folder>` was refused as `workspace file …
does not exist`, `restart <folder>` as `neither a workspace file nor a type workspace`, and a `--background` child was
started without the app's own `--…-dir` option, because its argv is rebuilt from the path and the port (§5).

**Decision.**

- `AppSpec.workspace` is `"file"` (the default) or `"folder"`: every place that asks "is this a workspace on disk"
  asks `Lifecycle.is_workspace`, and nothing is read from a folder before it is served (no port of its own). What the
  app opens with nothing named is remembered by its path when it has one.
- A workspace MAY carry `options` (`Dict[str, str]`): `background_command` appends them as `--key value`, `info()`
  answers them, discovery keeps them (`server_entry["options"]`), and a restart hands them to the app's `open_file` as
  keyword arguments — the ones named on the command line, else the running server's.
- An app whose serving commands take such options registers those commands itself and asks for the rest
  (`add_lifecycle_commands(commands=…)`).

**Consequences.** An app without options gets the argv of one that has none. Options are text; the app converts.
Pins: `tests/test_folder_workspace.py`, the demo `tests/demo_folder_cli.py`.

**Example.**

```python
SPEC = AppSpec(name="folderapp", cli_module="folderapp.cli", workspace="folder")
served.options = {"notes_dir": "/work/notes"}
# folderapp /data/pictures -b  ->  child: … open /data/pictures --port N --browser never --notes-dir /work/notes
```

**What you may change.** Another kind of workspace, through `Lifecycle.is_workspace`. Do not ask `Path.is_file()` in
a command, and do not read a folder workspace before it is served.

## 12. Strict options

**Context.** Measured: `stop --port 8799` — an option `stop` did not have — fell through to the config overrides and
stopped the only running server.

**Decision.** The app builds its CLI with `LiquifyApp(strict_flags=True)` (its choice; portail's docs recommend it,
and portail's own CLI does it): an undeclared option is refused naming the closest one.

**Consequences.** An option typed for the wrong command stops nothing. Pins:
`tests/test_cli.py::TestAnUnknownOptionIsRefused`.

**Example.**

```python
app = LiquifyApp(name="demoapp", description="The demo workspace app.", strict_flags=True)
# an option `stop` does not declare is refused, and nothing is stopped
```

**What you may change.** Nothing here: the option belongs to liquifai, the choice to the app.

## 13. The MCP server is a client of the served page

**Context.** What an app's person opened, edited and is looking at lives only in the serving process. An MCP server
that rebuilt the workspace from its file would answer about a different workspace than the one on screen.

**Decision.** `portail.mcp` is a base for an MCP server that RELAYS to the page's HTTP API (`ServerChoice.call`).
The process always starts, never starts the app, and answers every failure in-band (`{"error": ...}`); with nothing
running the error names the app's start command (`start_hint`). Servers are found by `portail.serving.running_servers`
— the identity-based discovery of §2 — imported at call time.

**Consequences.** A tool is a few lines: a route and its arguments. A tool reaches a client only when the client
reconnects the MCP process; restarting the web app does not refresh it. The page's routes are the one API both the
browser and the agent use, so the agent sees what the person sees. Usage: [`mcp.md`](mcp.md).

**Example.**

```python
server = make_server(SPEC, instructions="Tools over the demoapp workspace being served. Start with page_state.")
choice = ServerChoice(SPEC, start_hint="start one with `demoapp open <workspace.yaml>`")

@server.tool()
def page_state(target: Annotated[Target, choice.resolve], port: int = 0) -> Dict[str, Any]:
    return choice.call(target, "GET", "/api/state")
```

**What you may change.** What a failure says. Do not read a workspace file in the MCP process, do not start the app
from it, and do not raise out of a tool.

## 14. The user picks the server, through the SDK's resolvers

**Context.** Several servers of one app may run. Picking one by a rule (the lowest port) talks to the wrong workspace
whenever the person works in another, silently.

**Decision.** `ServerChoice` settles a `Target` per call:

- a `port` argument names a server and becomes the connection's;
- else the one chosen earlier while it runs (same host, port AND identity);
- else several running → the client's user is asked; one running → used after a one-time "connect?" whose "always"
  answer is kept per client name in `<state folder>/mcp-clients.json`.
- A client that cannot ask is refused while several run (naming the ports) and connects when one runs.
- The question is a `Resolve`/`Elicit` resolver pair, never `ctx.elicit()`; the target parameter
  (`Annotated[Target, choice.resolve]`) is filled by the resolvers and never advertised.

**Consequences.** The same question works on the older protocol (a request mid-call) and the newer one (an
input-required result and a retry): the SDK carries both, so it is asked once. The choice lives on the `ServerChoice`
instance — one MCP process per client connection — so a reconnect starts with none, and two apps in one process keep
their own. A state folder that cannot be written loses the "always", never the connection.

**Example.**

```text
page_state()            two demoapps run (8710, 8711) -> the client's user is asked which
page_state(port=8711)   no question; 8711 is this connection's server for the later calls
```

**What you may change.** The words of the question, and where the "always" is kept. Do not pick a server by a rule,
and do not call `ctx.elicit()`.

## 15. The advertised schemas are LLM-safe, the capabilities tools-only

**Context.** Strict function-calling APIs (an OpenAPI-3.0 subset) reject `$ref`, `const`, `additionalProperties`;
and the SDK advertises resources and prompts unconditionally, which baits clients into `resources/list` and makes some
models report the server as not connected.

**Decision.** `make_server` builds `liquifai.mcp.LLMSafeMCPServer` (a subclass of the MCP SDK 2.x
`mcp.server.mcpserver.MCPServer`). It runs every advertised `input_schema` / `output_schema` through
`confluid.sanitize_schema` and drops the unimplemented request handlers, deriving each method name from
`request_type.model_fields["method"].default`, so the tuple of request types is the one source.

**Consequences.** Real calls are still validated against the original argument model. The class is liquifai's;
portail holds no copy, and its `mcp` extra is `liquifai[mcp]` (§16).

**Example.**

```python
server = make_server(SPEC, instructions="…")      # an LLMSafeMCPServer
# every tool's advertised input_schema holds no "$ref" and no "$defs"; resources/list is not answered
```

**What you may change.** Nothing of the class here: a change to it is made in liquifai. Do not construct a bare
`MCPServer`.

## 16. `mcp` is an optional extra

**Context.** Most uses of portail (serving, the lifecycle commands, the page's shell) need no MCP SDK, and the SDK
pins a major version that has moved module paths before.

**Decision.** `portail[mcp]` is `liquifai[mcp]`, which brings the SDK (2.x: the 1.x module path does not exist in
2.x, hence a floor). `portail/mcp.py` imports it at module scope and nothing else in portail imports `portail.mcp`.
portail imports no LLM package at all (`tests/test_llm_free.py`).

**Consequences.** An app without the extra never loads the SDK; an app with an MCP server imports `portail.mcp` from
its own server module only.

**Example.**

```toml
[project.optional-dependencies]
mcp = ["liquifai[mcp]>=0.5.0"]
```

**What you may change.** The floor. Do not import `portail.mcp` from another portail module, and do not import an
LLM package.

## 17. One filter language, with the app's flags declared

**Context.** A records list is searched by what each record carries (`class = 7`, `class has 3, 7`, `snr 5..20`,
`class != @pred`) and by state the app keeps beside the record (whether the person edited it). The entries are typed
items of whatever data library the app uses; the state words differ per app.

**Decision.** `portail.query.parse(text, aliases=None, flags=None)` reads one grammar into a `Filter` applied to
`(record, state)`.

- Entries are unwrapped duck-typed (`values` / `labels`, else `value`, else the entry: `entry_values`), so portail
  depends on no data library.
- FLAGS are a parameter: a mapping of word → state key, `!key` for false (`flag_pairs` writes both words of a key).
  The default declares none, and an undeclared bare word is a NAME term (`state["name"]`).
- `numeric` is public so an app decides numeric-ness by the comparison's own rule.

**Consequences.** An app declares its flags once and passes them on every parse; `Filter.keys`, `state_keys` and
`names` tell it exactly which entries, state and names to work out. State never enters the record, so it never reaches
what the app writes back. A declaration naming no state key is refused at parse time. Usage: [`query.md`](query.md).

**Example.**

```python
FLAGS = flag_pairs("edited")                      # {"edited": "edited", "unedited": "!edited"}
wanted = parse("class = 7 and unedited", flags=FLAGS)
wanted({"class": 7}, {"edited": False})           # True
```

**What you may change.** The grammar, with `query.md` in the same change. Do not give the language a flag of its own,
and do not import a data library to read an entry.

## 18. The viewer's shapes are structural protocols

**Context.** A records viewer draws canvases of recordings from collections opened from paths; the domain packages
that provide them must not import the app (the app depends on them).

**Decision.** `portail.protocols` defines `Extent` (a `{"x0","x1","y0","y1"}` dict) and the runtime-checkable
`Canvas`, `Recording`, `Recordings` and `Opener` protocols. `Canvas.tile` is typed `Any` so portail needs no array
library.

**Consequences.** A domain package conforms by shape alone; `isinstance` checks member presence, never signatures, so
the protocols document the contract and the tests of each implementation hold it. Pins: `tests/test_protocols.py`.

**Example.**

```python
class Folder:                                    # imports nothing of portail
    def ids(self) -> List[str]: ...
    def get(self, recording_id: str) -> Recording: ...

isinstance(Folder(), Recordings)                 # True: by shape
```

**What you may change.** A member of a protocol, with every implementation's tests. Do not make an implementation
inherit from portail, and do not type a member with an array library's class.

## 19. Background work is a job: one list, one stop, no route

**Context.** A run over every record took minutes inside a request, with no progress and no stop; where an app had
several such runs, each grew a thread, a progress dict, a progress route and a page poll of its own. Two apps then
held two copies of one answer, differing in how the work stops, what a second start under a running key does, and the
shape of the state.

**Decision.** `portail.jobs` holds the one mechanism.

- A `Job` carries a count (`done` of `total` `unit`), a message, per-kind counts and its ending; `Jobs` starts each in
  a thread, one per key, and lists the running ones with the last `KEPT` ended.
- A stop is cooperative: the flag is set at once and read between items, by `stop_asked` (the work returns) or
  `check_stop()` (the work is thrown out, `JobStopped`); what was done is kept.
- A second start under a running key answers the running job; an app that would rather refuse asks `running(key)`
  first.
- The state holds both readings of an ending: the flags (`running`, `stopped`, `error`) and the one word `status`.
- portail mounts no route: each app answers the list and the stop in its own shape.

**Consequences.** An app keeps a `Jobs` on its workspace and two routes. A failed work's `error` names the exception's
type; its `message` (`<title> failed: <text>`) is the line a page says. Jobs are never workspace content: a restart
empties the list. Usage: [`jobs.md`](jobs.md). Pins: `tests/test_jobs.py`.

**Example.**

```python
def export(job: Job) -> dict:
    for n, record in enumerate(records, start=1):
        if job.stop_asked:          # read between records
            break
        write(record)
        job.step(n)
    return {"message": f"exported {job.done} record(s)"}

job = jobs.start("export", "exporting the records", export, total=len(records))
```

**What you may change.** What a job's state carries, and `KEPT`. Do not stop a job by interrupting its thread, do not
import Flask in `portail.jobs`, and do not mount a route for it.

## 20. Every pane sits in one layout, and moves by its handle

**Context.** A page of several panes had them in fixed containers: a column on the left, a column on the right, a
strip at the bottom, each container with dividers of its own. A pane could be resized inside its container but never
leave it, and each app wrote its own containers and dividers.

**Decision.** `portail/layout.js` holds every pane of a page in ONE tree of rows and columns whose ends name the
panes; `share` is a node's room beside its siblings (never pixels).

- **A drop.** A pane is dragged by its `data-pane-handle`. The zone is the edge of the pane under the pointer nearest
  to it, and a drop wraps that pane and the dropped one in a split of the drop's direction, the two sharing the pane's
  room. The tree is then put in its one form: a split of one child is that child, and a split inside one of its own
  direction joins it, each child keeping its room.
- **The layout's own edge.** Within `EDGE_PX` of the whole layout's edge the target is the whole layout: without it,
  no move could put a pane under all the others again once no row runs the full width.
- **Elements are moved, not built.** The layout moves the page's own elements, and only those whose place changed:
  moving an element out of the document and back resets its scroll, so an open or a close moves nothing.
- **Shown, outside, folded.** A pane the page says is not shown is not displayed and keeps its leaf; one the page has
  put outside the layout's own containers is left there. A pane the page says is FOLDED keeps its place at the size of
  its head, and a border beside it moves room between the open panes around it.
- **Borders.** A border moves only the room the shares divide (a padded pane drifted from the pointer by its padding
  otherwise), and it is a focusable separator whose arrow keys move it.
- **A click.** A press under 4 px is the handle's click, because a handle is often a button already.
- The page keeps the tree; `portail.layout.checked_layout` is the same shape rule for an app that keeps it on the
  server.

**Consequences.** An app hands its panes to the layout and keeps no containers or dividers of its own. A saved tree
that is no layout draws the default, and a name the page never adds stays in the tree, so a layout survives a page that
lacks one of its panes. Usage: [`layout.md`](layout.md). Pins: `tests/test_layout.py`.

**Example.**

```js
const layout = Portail.layout(document.getElementById("panes"), {
  default: { row: [{ pane: "list", share: 1 }, { pane: "picture", share: 3 }] },
  saved: keptLayout,                     // null on a first visit
  save: (tree) => keep(tree),            // once per drop, once per border let go
});
layout.add("list", document.getElementById("list"));
layout.add("picture", document.getElementById("picture"));
```

**What you may change.** The zones' sizes and the keys' step. `checked_layout` and `layout.js`'s `parsed` are one
shape rule written twice: change both. Do not build a pane's element again to move it, and do not store pixels in the
tree.

## 21. `portail list` finds an app by its entry point

**Context.** Each app lists its own servers (`<name> list`). With several apps installed, seeing what runs meant one
command per app, and portail imports nothing of an app (§1), so it cannot know their names.

**Decision.** An app names its `AppSpec` under the `portail.apps` entry points of its `pyproject.toml`. `portail list`
(`cli.list_apps`) loads every such entry point, sorted by name, and asks each spec through
`serving.running_servers`, the probe `<name> list` uses (§2). A server's line is `cli.server_line` in both commands,
with the app's name in front; an app running nothing is `not running`. An entry point that does not load, or loads
something that is no `AppSpec`, is one line naming why, and the others are still listed.

**Consequences.** An app without the entry point is invisible to `portail list` and loses nothing else. Every
installed app's spec module is imported in one process, so two apps must not register their workspace class under one
configuration name (the README's step 2). Pins: `tests/test_portail_list.py`.

**Example.**

```toml
[project.entry-points."portail.apps"]
demoapp = "demoapp.cli:SPEC"
```

**What you may change.** What a line says, in `cli.server_line` for both commands. Do not list app names in portail,
and do not let one entry point that fails stop the listing.

## 22. Slices, the sort and tags: one rule on the server, a page piece that keeps nothing

**Context.** A records list is filtered, sorted and tagged in every app that has one. Each app wrote its own controls
and its own spelling, and a control that kept its own state drifted from the filter the page had applied.

**Decision.** The filter text is the one state. Each feature is a rule in `portail.query` and a page piece that is
handed what it reads, its apply and its save, and keeps nothing itself. User rulings: an app keeps its slices in its
own workspace file; the sort control is one implementation shared by every app; tags are a row on the thing and a
menu that writes the filter.

- **A slice** is a filter kept under a name. The app keeps `{name: filter}`; `checked_slices` refuses a blank or
  repeated name and a filter `parse` cannot read (read without the app's flags and aliases), naming the slice, and
  keeps the order given, which is the chips' order. `Portail.slices` (`slices.js`) draws the chips; a chip is lit
  while the filter applied is its own, however it got there.
- **A sort** is one spelling: `[-]<key>`, or `?<seed>` for a random order. `random_seed` reads the seed (one that is
  no whole number is a `QueryError`) and `shuffled` places each item by a hash of the seed and its id, never its
  position, so the pages of a list, a reload and a filter keep the order. `Portail.sort` (`sort.js`) is an entry per
  key with ↓ ↑ random beside it.
- **Tags** are drawn by `Portail.tagRow` (a thing's tags as chips, `+ tag` offering the tags in use that the thing
  lacks) and `Portail.tagMenu` (a `− word +` line per tag with its count). The menu writes the filter through
  `Portail.tagTerms(filter, word, how, key)`: `+` adds the word to the one `<key> has a, b` term, `−` writes
  `<key> != word`, a lit sign takes the word out, a word is never in both, and every other term keeps its place.

**Consequences.** A chip, a sort entry or a tag sign applies exactly what typing the same text does, so a list, a map
and anything else that reads the filter follow with no code of their own. A slice row is drawn again whenever the
filter changes, so its handlers are SET on the element, never added: a row made again answers each click once.
`random` is written as a word: the glyphs ⤨ and ⤮ were too small to read at a list's font size. A tags menu made
again on the same button closes the one open. Usage: [`query.md`](query.md). Pins:
`tests/test_query.py::TestASliceIsANamedFilter`, `::TestARandomSort`, `tests/test_slices.py`, `tests/test_sort.py`,
`tests/test_tags.py`.

**Example.**

```python
slices = checked_slices({"hard": "snr < 5", "mine": "class has 3, 7"})   # the chips, in this order
seed = random_seed("?17")                                                # 17; random_seed("-snr") is None
page = shuffled(records, seed, key=lambda record: record["id"])          # the same order on every page and reload
```

**What you may change.** How a piece looks, and what it offers. Do not keep a filter, a sort or a tag choice in a
piece, do not add a second spelling of a sort, and do not add a handler where one is set.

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
person changed it. Usage: [`columns.md`](columns.md). Pins: `tests/test_columns.py`.

**Example.**

```js
const columns = Portail.columns(table, {
  saved: keptColumns,                    // null on a first visit
  save: (state) => keep(state),          // once per drag let go, per reset and per cut moved
  cut: (column) => (column === "name" ? "left" : "right"),
});
tbody.insertAdjacentHTML("beforeend", moreRows);   // the new rows have the widths: no call
```

**What you may change.** The grip's look and the smallest width. Do not set a width on a cell, and do not ask in a
second place whether a click fell on an ellipsis.

## 24. A payload is drawn by the word it carries

**Context.** A page that decides what to draw from the shapes of the arrays it is handed has to guess: whether a
few values are points or a line, and which array is the x axis.

**Decision.** `Portail.drawPayload` (`payloads.js`) reads `payload` — `table`, `series` or `scatter` — and draws
that form; it never reads a shape to decide what something is (a falling series is lines, four points are points). A
`null` is a value nobody has: a gap in a line, a point left out, `–` in a cell. An answer carrying `error` in place
of `payload` is drawn as its words. The colours are the caller's (`colour(label, classes, value)`), else eight fixed
hues then grey. The forms are those recordstream's `payload_json` writes.

**Consequences.** An app draws a new plot by answering a payload, with no drawing code of its own. A change to
recordstream's forms is a change to `payloads.js` in the same step. Usage: [`payloads.md`](payloads.md). Pins:
`tests/test_payloads.py`.

**Example.**

```json
{"payload": "series", "x": {"label": "width", "unit": "px", "values": [0, 10, 20], "step": 10},
 "lines": [{"name": "boxes", "values": [2, 8, 4]}]}
```

**What you may change.** How a form is drawn, and a new form with its word. Do not decide a form from the shape of
an array.

## 25. A remote job is a job: its status the same, its phase its own, its handle in a file

**Context.** A job's work outgrew the server's machine: an embedding run wants a GPU elsewhere. Run there, the work
waits in a queue before it starts, moves its data first and its result last, and goes on when the server that
started it is stopped. Pages tell a running job by `status == "running"` in many places, so a new status word for a
queued run would read as an ended job.

**Decision.** `portail.jobs.remote` holds the seam, and the job stays one of `Jobs`.

- `Runner` (`submit`, `poll`, `stop`, `fetch`) is all a job asks of what runs it; portail ships none.
- `Jobs.start_remote` is `Jobs.start` with a work that follows the run (`remote.follow`), so what a registry adds to
  every job — its output, a gate — it adds to this one. A local job is `Jobs.start` as it was: no local runner.
- `status` and `running` keep their meaning; `phase` (`queued`, `fetching`, `running`) says where a remote run stands,
  `""` for a local job and once a job ended.
- A stop is passed on to the runner; the job is `stopped` once the runner says so — the run is the job's work.
- A runner out of reach keeps the job running, saying since when; only the runner's word ends it.
- A running remote job is a line of `Handles` (`remote_jobs.jsonl`), dropped once it ended; `Jobs.reattach` follows
  on from each line after a restart and never submits again.

**Consequences.** An app hands in a runner, a staging folder and its `finished`; nothing of a page changes but what it
may show of `phase`. A daemon thread killed with its server leaves its line, which is how a restart finds the run.
Usage: [`jobs.md`](jobs.md). Pins: `tests/test_remote_jobs.py`.

**What you may change.** `LOOK_S`, `FETCH_TRIES`, and what a line keeps. Do not give a remote job a `status` a local
one cannot have, do not end it on a runner out of reach, and do not submit a run again on a restart.

## 26. Work on another machine moves folders through a store, and a worker holds its data in a cache

**Context.** A remote job (§25) needs a place for its bundle and result, and a worker needs the files the job reads.
There was no results store, no data origin and no cache. Shared file systems are not on every worker, and a cloud
worker reaches only what is offered over the network.

**Decision.** `portail.remote`:

- A **store** is a folder by URL, `file://` or `sftp://` (fsspec, paramiko, the `remote` extra). A file is written
  under a temporary name and renamed; a folder's named file goes last (`put_folder(last=)`), a folder is fetched into
  staging and renamed; `create` makes a mark for one caller only. An SFTP host is trusted only by a known key.
- A **cache** holds a job's files by a MANIFEST of rooted names (`$NAME#path`, size, whole-second time): fetched from
  each root's origin once, checked against the origin before and the manifest after, time set to the origin's, pinned
  while held, the least recently used evicted down to a size; one fetcher at a time through a lock file.
- **`portail worker run <job>`** runs one job folder (`job.json`, `bundle/`) end to end: the command's roots set to
  the cache's copies, its progress copied and a stop passed on every 10 s, the result put back with `done.json`
  last, `ended.json` (exit, stop asked, error) last of all.

**Consequences.** A command a worker runs knows nothing of stores: it reads a bundle and its roots, and writes `out/`
with `progress.json`, a file written last, and exit 3 when a `stop` mark stopped it. A queue (Prefect, a cluster)
only has to start `portail worker run` with a job's URL. The fetch holds the lock for the whole fetch: a job whose
files are all cached waits for another's fetch. Usage: [`remote.md`](remote.md). Pins: `tests/test_remote_store.py`,
`tests/test_remote_cache.py`, `tests/test_worker_run.py`.

**What you may change.** The cache's index and eviction order, the look interval, more URL kinds. Do not write a
file under its own name before it is whole, do not trust a host on first sight, do not run a command before every
file of its manifest is checked, and do not write the result's last file or `ended.json` before what they vouch for.

## 27. Prefect is the queue, reached by its REST API, and the lease is portail's

**Context.** §25's runner needs a queue workers launched anywhere register with. Prefect 3 is open source, has
pools of workers that poll for work, and a REST API; its package brings about 55 others (FastAPI, SQLAlchemy, a
telemetry client) and pins pydantic. Its REST API ships no code to a worker, and a self-hosted server marks a run
whose worker vanished CRASHED only through an automation someone configures. Checked on Prefect 3.9.8: a pool, a
flow and a deployment made over REST, a module entrypoint found through `PYTHONPATH`, a run COMPLETED by a process
worker; CANCELLING on a run no worker took ends it CANCELLED; a run that ended refuses CRASHED.

**Decision.** `portail.remote.prefect_queue`, with Prefect in an environment of its own:

- A pool is a `process` work pool with the deployment `portail-job/<pool>`, entrypoint `portail_flow:run_job`: a file
  in `portail/remote/flow/` that imports only Prefect, put first on the worker's `PYTHONPATH` by `portail worker
  start`. Its run is `portail worker run <job> --attempt <flow run id>` and always completes.
- `PrefectRunner` (§25's `Runner`) keeps a job's state in its folder in the store: `run.json` (the attempt),
  `alive`, `progress.json`, `ended.json`. Prefect says only whether a run waits, runs or ended.
- The lease: a worker's `alive` unchanged for `lease_s` by the server's clock is a lost worker — its run set CRASHED,
  the job submitted again, as a crashed run is, up to `tries`; the given-up worker puts nothing back.

**Consequences.** Nothing of Prefect is in portail's environment or an app's. A worker needs portail, Prefect's
environment and the store's and origins' addresses. A worker's status is Prefect's heartbeat: a worker gone shows
ONLINE a while longer. Usage: [`remote.md`](remote.md#prefect-as-the-queue). Pins: `tests/test_prefect_queue.py`
(against `tests/fake_prefect.py`), `tests/test_prefect_real.py` (slow, a real Prefect named by
`PORTAIL_TEST_PREFECT`).

**What you may change.** The lease and the tries, what `pools` shows, other pool types. Do not import Prefect in
portail, do not judge a lease by comparing the worker's clock with the server's, and do not let a given-up attempt
put a result back.

## 28. Every failure of a remote job has its recovery and its test

**Context.** §26 and §27 put a job's work on machines that die, networks that drop and servers that restart. A
recovery nobody proved is a guess, and some only show on a real queue: a worker killed with its process, Prefect
restarted mid-run, the server that submitted started again.

**Decision.** The failure table of [`remote.md`](remote.md#when-something-fails), one test per row; the rows only a
real queue proves run in `tests/test_remote_failures.py` (slow) on a Prefect server, two `portail worker start`
processes and two SFTP servers started by the test. Four recoveries were built for it:

- One run per key: `keys/<key>.json` created only if absent (`Store.create`); a second submit follows the run that
  holds it, a run that ended gives it up, and a lease naming no run yet is given `SUBMIT_S` (600 s) to start.
- An origin out of reach: the cache asks again, 2 s doubling to 60 s, saying since when, and fails after
  `origin_wait_s` (600 s). A file missing, a refused login or this machine's disk full (`ENOSPC`, `EDQUOT`, `EROFS`)
  is no reach and fails at once.
- `portail worker run` ends every error in `ended.json` — never "COMPLETED without ended.json" — and SIGTERM (Prefect's
  cancel) ends the command and the job as stopped.
- A stop not taken up within `stop_grace_s` (120 s) is a cancel in Prefect.

**Consequences.** A crash is submitted again up to 2 attempts. The slow suite needs a Prefect of its own
(`PORTAIL_TEST_PREFECT`) and takes minutes.

**What you may change.** The waits and the tries. Do not drop a row's test, do not let any error leave a job without
`ended.json`, and do not take this machine's disk for an origin out of reach.

## 29. The queue's server and its workers are services of the user, and an origin on the worker is read in place

**Context.** A worker or a server started in a terminal ends with it. The machine that holds the data can be a
worker too, and copying its own disk into a cache on that same disk only doubles it.

**Decision.** `portail.remote.install`: `portail server install` and `portail worker install` write a launchd agent
(macOS) or a systemd user unit (Linux) — every command by its full path, Prefect's folder first on `PATH`, started at
login and again 30 s after it ends — and load it afresh; `--print-only` shows it. Windows is refused in words.
`Cache(in_place=True)` checks a `file://` origin's files against the manifest and hands its folder to the job;
`portail worker run` does so unless the settings say `in_place: false`. An app reads the settings only through
`runner_from` and `compute_status`.

**Consequences.** A worker on the data's machine runs on the data where it lies; nothing guards it against a file
changed while the job runs, as nothing does on the server either. A user unit on Linux needs linger to outlive a
logout.

**What you may change.** The throttle, the labels, a Windows service. Do not install anything but for the user
running the command, and do not let an app read `compute.yaml` on its own.

