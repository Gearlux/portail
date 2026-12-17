# portail

The framework a workspace web app is built on. An app serves ONE object — its *workspace* — behind a Flask page and
is managed from the command line. portail holds everything that does not depend on what the workspace holds:

- **serving** in the foreground or detached (`--background`), the port settled before anything starts, the browser
  opened once the server answers;
- **`stop` / `restart` / `list`** by the server's IDENTITY (its live `/api/meta` answer), never by a port alone, and
  **`portail list`**: the running servers of every installed app at once;
- **the page's shell**: `/api/meta`, the ⏻ and ↻ buttons, and every open page told when its server goes;
- **jobs**: background work with its progress and a cooperative stop
  ([docs/jobs.md](https://github.com/Gearlux/portail/blob/main/docs/jobs.md)), and work run on another machine:
  a store over SFTP, a worker's data cache, **`portail worker run`**, and Prefect as the queue (**`portail pool
  create`**, **`portail pools`**, **`portail worker start`**)
  ([docs/remote.md](https://github.com/Gearlux/portail/blob/main/docs/remote.md));
- **a table's columns**: resized by their headers, a long value cut at either end
  ([docs/columns.md](https://github.com/Gearlux/portail/blob/main/docs/columns.md));
- **the panes' layout**: every pane of a page in one layout of rows and columns, dragged to the left, right, top or
  bottom of another ([docs/layout.md](https://github.com/Gearlux/portail/blob/main/docs/layout.md));
- **a payload drawn**: a table, lines over one axis or named points, drawn from their JSON form by the word they carry
  ([docs/payloads.md](https://github.com/Gearlux/portail/blob/main/docs/payloads.md));
- the MCP server base ([docs/mcp.md](https://github.com/Gearlux/portail/blob/main/docs/mcp.md)) and the filter
  language a records list is searched with, its filters kept under a name as slices, and its sort — a key, ↓ ↑ and a
  random order ([docs/query.md](https://github.com/Gearlux/portail/blob/main/docs/query.md)).

What each lifecycle command does, in user terms:
[docs/serving.md](https://github.com/Gearlux/portail/blob/main/docs/serving.md). Why it works this way:
[docs/architecture.md](https://github.com/Gearlux/portail/blob/main/docs/architecture.md).

## Install

```bash
pip install portail          # serving, the CLI commands, the page's shell
pip install "portail[mcp]"   # + the MCP server base
```

## Quickstart: an app on portail

### 1. Say who the app is — `AppSpec`

```python
from portail import AppSpec, Hooks

SPEC = AppSpec(
    name="demoapp",               # every message, file and log name: `demoapp stop`, demoapp.log
    cli_module="demoapp.cli",     # what `python -m` runs for a --background child and the page's ↻
    default_port=8710,
    hooks=Hooks(),                # optional, see below
)
```

The per-user state (the server registry, the last served workspace) lives in `~/.demoapp` unless `state_folder`
names another folder; environment variables are named through `SPEC.env("continue_folder")` →
`DEMOAPP_CONTINUE_FOLDER`.

Name the spec under the `portail.apps` entry points of the app's `pyproject.toml`, so `portail list` lists its
servers beside every other app's:

```toml
[project.entry-points."portail.apps"]
demoapp = "demoapp.cli:SPEC"
```

### 2. Implement `Served` — the workspace as portail sees it

```python
class DemoWorkspace:
    def __init__(self, path: str = "", template: str = "", port: int = 8710) -> None:
        self.host, self.port, self.path, self.template, self.title = "127.0.0.1", port, path, template, "workspace"

    def state_dir(self) -> Path:                 # its folder (a never-saved one: a temp folder); cheap, never raises
        if not self.path and self._scratch is None:
            self._scratch = serving.scratch_folder("demoapp-")
        return serving.workspace_folder(self.path, self._scratch)

    def info(self) -> dict:                      # what /api/meta answers under "workspace"
        return {"path": self.path, "template": self.template, "state_dir": str(self.state_dir()), "dirty": False}
```

`path` is the workspace's file (absolute, `""` when never saved), `template` the type it was opened from (`""` for
none). A workspace class registered with confluid (`@configurable`) takes the app's name there,
`@configurable(name="DemoappWorkspace")`: `portail list` loads every installed app's spec in one process, and two
classes registered under one name replace each other. `info()["dirty"]` with a `path` makes ⏻ and ↻ ask before losing unsaved changes.

A workspace TYPE is `<type>.yaml` beside the folder `<type>/` of its graphs. `portail.types.Types(group, own)` finds
them: the app's own folder first, then each folder another package names under the entry-point group
(`[project.entry-points."demoapp.workspaces"] mypkg = "mypkg.types"`) — `names()`, `file(name)`, `description(name)`
(the type file's first line after its dash), `folders()`.

### 3. Add the lifecycle commands to the app's own CLI

```python
from liquifai import LiquifyApp
from portail.cli import add_lifecycle_commands

app = LiquifyApp(name="demoapp", description="The demo workspace app.", strict_flags=True)
lifecycle = add_lifecycle_commands(
    app,
    SPEC,
    open_file=open_file,              # (absolute path) -> Served; raise a LiquifaiError for a file it refuses
    open_empty=DemoWorkspace,         # () -> Served
    open_type=open_type,              # (type name) -> Served; leave out for an app without types
    type_names=lambda: ["classification", "detection"],
    create_app=create_app,            # (Server) -> Flask; leave out to serve the bare shell
)

if __name__ == "__main__":
    app.run()
```

This registers `demoapp [workspace.yaml]` (the default command), `demoapp workspace <type>`, `demoapp stop [target]
[--all]`, `demoapp restart [target] [--empty]` and `demoapp list`, with `--auto-port`, `--port`, `--background`/`-b`
and `--browser always|new|never` on the serving commands. `strict_flags=True` is the app's choice — and the recommended
one: a misspelled option is then refused instead of silently dropped.

**An app that serves a folder** says so — `AppSpec(..., workspace="folder")` — and its `open_file` is handed the
folder's absolute path. Nothing is read from the folder before it is served, so its port is the default one or
`--port`.

**A serving option of the app's own** (`--notes-dir`, say): the workspace carries it as `options = {"notes_dir": "/n"}`
and answers it under `options` in `info()`. The app registers `open` and `restart` itself, asks portail for the other
commands, and hands the option on:

```python
lifecycle = add_lifecycle_commands(app, SPEC, open_file=open_folder, open_empty=open_here, commands=("stop", "list"))

@app.command(name="open", default=True, positionals=["folder"], short={"b": "background"})
def open_(folder: str = "", notes_dir: str = "", port: int = 0, background: bool = False) -> None:
    lifecycle.open(folder, port=port, background=background, options={"notes_dir": notes_dir} if notes_dir else {})
```

`open_file` then receives it as a keyword argument (`open_folder(path, notes_dir="/n")`), a `--background` child is
started with `--notes-dir /n`, and a restart that names no option serves with the ones the running server has.

### 4. Mount the shell on the app's Flask app

```python
from flask import Flask
from portail.serving import Server
from portail.web import mount_shell

def create_app(server: Server) -> Flask:
    app = Flask("demoapp", static_folder=None)

    @app.get("/")
    def index():
        return PAGE   # the app's own page

    return mount_shell(app, server)   # AFTER the app's own "/" — the shell's minimal page only fills a gap
```

The page loads the shell with relative addresses and names where ⏻ and ↻ go:

```html
<link rel="stylesheet" href="portail/shell.css">
<header id="top">…</header>
<script src="portail/shell.js"></script>
<script>Portail.start({ buttons: "#top" });</script>
```

`shell.css` also declares the page dark (`color-scheme: dark`) and draws every scrollbar from `--text` and `--bg`; a
light page sets `color-scheme: light` in a style sheet linked after it.

A page with a light and a dark theme loads `portail/theme.js` in its head, naming its app, and puts the switch where it
wants it:

```html
<script src="portail/theme.js" data-app="demo"></script>
…
<span class="portail-theme" title="the page's theme: automatic follows the browser's own">
  <button type="button" data-theme="auto">auto</button><button type="button" data-theme="light">light</button><button type="button" data-theme="dark">dark</button>
</span>
```

The choice — *auto* (the browser's own `prefers-color-scheme`, followed as it changes; the default), *light* or
*dark* — is kept in the browser (`localStorage`, `<app>:theme`) for every workspace of the app. The theme in force is
`<html data-theme="dark|light">`: the page's style sheet holds a palette per theme (`:root` and
`:root[data-theme="light"]`), and `shell.css` makes what the browser draws itself light with it. A page shown in a
frame of a page of the same origin that has a theme — an app hosting another — follows the host's theme as it changes,
and its own switch is hidden (`<html data-theme-host>`).

`Portail.beforeLeaving = async (what) => true` lets the page ask its own question before ⏻ / ↻ (return `false` to
stay); `Portail.toast` is how a refusal is said. `create_shell(server)` is a Flask app holding only the shell.

`Portail.mountRecent("#recent")` draws the workspaces the app served before (`GET api/recent`), most recent first,
each named by the title its file gives it, else by its file's name (`Portail.workspaceName`), with a field for a file
that is not listed; a click serves that workspace in place of the one shown
(`Portail.open(path)`, `POST api/open`) and reloads the tab on its server. A workspace another server already shows
takes the tab there, after asking whether to stop the server it leaves ("Remember my choice" keeps the answer,
`api/open-elsewhere`). The page decides where and when the list
is shown — a workspace with no file yet is the usual place. `Portail.openEmpty()` serves a new empty workspace — what
a bare `<name>` serves — in place of the one shown (`POST api/open {"empty": true}`, `<name> restart --empty`).

## Hooks

| hook | runs | for |
| --- | --- | --- |
| `prepare(served)` | in the TERMINAL, before the server registers or a `--background` child starts | checks the person must read, a page to build |
| `starting(served)` | in the serving process, before the page answers | startup jobs, a cleanup |
| `leaving(served)` | on every way out, after the open pages were told | keep unsaved work |
| `holds_work(folder)` | when a never-saved workspace's folder is looked at | whether a restart should continue it |
| `kept_until()` | in messages | how long such work is kept, in words |
| `continued(folder, template)` | on a restart that continues a never-saved workspace | open it from its folder |

A hook that fails is logged and serving goes on. Without `continued` a restart never continues a never-saved
workspace: it opens what it names.

## For a Python caller

`portail.serving.running_servers(spec)` lists every server of the app that answers right now, lowest port first —
each entry carries `host`, `port`, `label`, `identity`, `path`, `template`, `state_dir` and `pid`.
`portail.serving.post_json` / `get_json` talk to one of them, with every failure one `ServeError` line.

## Jobs, the MCP server base, the filter language, hosting, the protocols

- **Jobs**: `portail.jobs.Jobs().start(key, title, work)` runs `work(job)` in a thread of its own; the work steps
  the job (`job.step()`), reads the stop between items (`job.stop_asked`, or `job.check_stop()`), and `Jobs.list()`
  is what the app's page polls, through the two routes `portail.web.mount_jobs(app, lambda: jobs)` adds (`GET
  api/jobs`, `DELETE api/jobs/<id>`). `portail.jobs.output.LoggedJobs` keeps what each job says in a file,
  `portail.jobs.history.History` its ending past a restart, `portail.jobs.slow.Slow` answers a slow request at once
  and follows the work with a job. See [docs/jobs.md](https://github.com/Gearlux/portail/blob/main/docs/jobs.md).
- **MCP server base** (`pip install portail[mcp]`): `portail.mcp.make_server(spec, instructions)` and
  `ServerChoice(spec, start_hint=...)` give an app tools that relay to its running page. The user picks the server —
  a `port` argument, a question to the user, or a kept "always" answer — and every failure answers in-band. See
  [docs/mcp.md](https://github.com/Gearlux/portail/blob/main/docs/mcp.md).
- **Filter language**: `portail.query.parse(text, aliases=..., flags=...)` reads `class = 7`, `class has 3, 7`,
  `snr 5..20`, `class != @pred`, a name search, and the app's own flag words (`flag_pairs("edited")`). A filter
  kept under a name is a slice: `checked_slices({name: filter})` checks them, and `portail/slices.js`
  (`Portail.slices`) draws them as chips beside the page's filter. A list's sort is `[-]<key>` or `?<seed>` (a
  random order: `random_seed`, `shuffled`), drawn by `portail/sort.js` (`Portail.sort`) as an entry per key with
  ↓ ↑ random beside it. See [docs/query.md](https://github.com/Gearlux/portail/blob/main/docs/query.md).
- **One app hosted in another**: subclass `portail.hosted.Hosted` and say how its workspace opens (`_open(chosen,
  file)` → the workspace and its WSGI app) and how it is left (`_leave`, `_forget`). The host wraps its own WSGI app
  with `hosted.mounted(app.wsgi_app)`: requests under the prefix are the hosted app's, with the prefix carried in
  `SCRIPT_NAME`. A host for which the app is optional holds it in a `HostTab(module, missing, make, prefix,
  refusal)`, made the first time it is used and refused in the host's words when the package is missing.
- **Protocols**: `portail.protocols` holds the structural `Canvas`, `Recording`, `Recordings` and `Opener` a domain
  package implements without importing the app.

## License

[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0) (the `LICENSE` file): free for personal, academic and other noncommercial use. Commercial use needs a separate licence from the author.
