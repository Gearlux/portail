# Serving, stopping and restarting

What the lifecycle commands an app gets from portail do, in the words of the person typing them. `<name>` is the
app's own command (`AppSpec.name`).

## Starting

- `<name>` serves an EMPTY workspace; `<name> <workspace.yaml>` opens a saved one; `<name> workspace <type>` opens a
  NEW workspace of a type (when the app has types).
- An app whose workspace is a FOLDER takes `<name> <folder>`; what a bare `<name>` serves is the app's choice (the
  folder it is typed in, say), and a bare `restart` serves it again. `stop` and `restart` name such a server by its
  folder or its port.
- An app may add serving options of its own to `open` and `restart`. A background start and a restart serve with
  them again; a restart that names one replaces it.
- The command prints nothing alarming when the app already answers on the address: it says
  `<name> is already running — serving …`, the URL alone on its line (so a terminal makes it clickable), and how to
  stop or restart it.
- **A workspace already served is opened where it is served**, on whatever port it took (an earlier `--auto-port`
  included): `open` answers with that server's address and starts no second one. `--port N` serves on N all the same.
- **A saved workspace keeps its port.** When ANOTHER workspace of the app answers there, the command asks
  `… launch <it> on port N? [Y/n]` (Enter = yes); without a terminal it refuses and names `--auto-port`. A port held by
  a program that is not the app is one `Error:` line naming it — `--auto-port` goes around it.
- **A new type workspace finds its own port** — whoever holds the default one — and asks nothing, unless `--port N`
  names the port (then it is not moved unless `--auto-port` is typed too) or `--auto-port false` turns it off.
- `--port N` serves on N; anything that is not a port number is one located error.
- `--background` / `-b` serves in a detached process and gives the terminal back once the server ANSWERS: the report
  names the address, the pid and the log file. A child that dies before it answers is an error carrying its own last
  output; one still coming up after 30 s is said as such. When the same workspace already answers, no child is
  started: the already-running report is printed.
- `--browser new` (the default of the serving commands) opens the default browser once a server THIS command started
  answers; `always` also opens the one already running; `never` opens none. A machine without a browser gets one line
  naming the address. A background child never opens a tab: the terminal does, once the child answers.
- A workspace that carries `page` (a `str`, `?item=7`) has its tab opened on it — `http://127.0.0.1:8790/?item=7` —
  for a command that named one thing of the workspace. It is read when the browser is opened and nowhere else.

## Listing

`<name> list` prints one line per running server, lowest port first: its port, what it serves (its file, `the <type>
type workspace`, or `an empty workspace`) and its URL, last. Only servers that ANSWER as the app are listed; a stale
registry entry is dropped.

`portail list` does the same for every installed app at once: each app's lines with its name in front, the apps by
name, and `not running` for an app with no server answering:

```text
$ portail list
demoapp    8710  /home/me/first.workspace.yaml  http://127.0.0.1:8710
demoapp    8711  the detection type workspace  http://127.0.0.1:8711
folderapp  not running
```

An app is listed when it names its `AppSpec` under the `portail.apps` entry points of its `pyproject.toml`
(`demoapp = "demoapp.cli:SPEC"`); an entry point that does not load, or loads no `AppSpec`, is one line naming why,
and the other apps are still listed.

## Stopping

- `<name> stop` stops the one running server; with several it lists them and asks which (`a` = all, a number, `q` =
  none). Without a terminal it refuses and names `--all`.
- `<name> stop <file>`, `<name> stop <type>` and `<name> stop <port>` stop the server SERVING that — wherever it runs,
  a server moved by `--auto-port` included. A port names a server exactly as its workspace does; a file or type
  spelled like a number wins.
- `<name> stop --all` stops every running server without asking — and with none answering says so and stops nothing.
- A stop signals only the processes LISTENING on the ports of the servers it stops: SIGTERM, then SIGKILL after 30
  seconds — a server that exits sooner ends the wait at once, so the wait is the time a slow server gets to keep its
  unsaved work. A process that binds no port (an MCP server of a client, say) is never touched.
- **A stop never ends something that is not the app.** When nothing the registry knows serves what was named, the stop
  asks the workspace's own port: a server of the app answering as that workspace is stopped; one serving something
  else is refused, naming both and the command that stops the one running; a listener that does not answer as the app
  is refused — `port N is held by something that is not <name> (pid … ) — not stopping it`. A server too stuck to
  answer its status check is refused the same way: end it with `kill <pid>`.
- When the lookup of who listens cannot be made (no `ss`, a hung `lsof`), the stop says so — it never claims the port
  is free.

## Restarting

- `<name> restart` serves the workspace served LAST again (a file, a type, or an empty one) — the dev loop: a fresh
  process picks up changed code. `<name> restart <file|type|port>` names another; `--port N` moves it.
- `restart <port>` opens what the LIVE server on that port serves, keeps that port, and refuses before stopping
  anything when the file it serves is gone, or when a program that is not the app holds the port (the same words a
  stop gives).
- `restart` defaults to `--browser never`: the tab of the server it stopped is usually still open — and reloads.
- **A never-saved workspace is CONTINUED** (when the app keeps one, `Hooks.continued`): bare (when the last served
  workspace was a never-saved one), by its port, or by the type of the one running or served last, it comes back in
  its own folder with what it held. A server still running is stopped first — it keeps its work on its way out — and
  one that is not running comes back where it was served, unless a SAVED workspace serves that port now: then the
  restart refuses, naming both and the `--port` that continues it on a free port. After a Save the older never-saved
  workspaces are no longer "the one served last".
- `stop` of a never-saved workspace with work says where it is kept and which restart continues it; a fresh
  never-saved start while one with work is left behind says so, and starts.

## The page

- ⏻ stops the server the way `<name> stop` does and closes the tab (a browser that refuses to close it shows
  `<name> has exited.` with how to start it again). ↻ restarts it through `<name> restart <port> --background` and
  reloads the tab once the fresh server answers; when none comes back within a minute the page names the restart's
  log. Both ask first when a SAVED workspace has unsaved changes.
- Every open page hears when its server goes — a stop, Ctrl+C, the terminal closed, ⏻ or ↻ in another tab: a stop
  shows what ⏻ shows, a restart waits for the new server and reloads. A server that dies without a word (kill -9, a
  crash) shows `<name> is not answering` with a Retry after three seconds, and the bar goes when it answers again.
- All tabs of one server share ONE connection for this (a browser allows six per server).

## The workspaces opened before

Every workspace file a command serves is put at the head of `recent-workspaces.json` in the app's state folder: its
path and when it was opened, the last twenty, a file once. `serving.recent_workspaces(spec)` reads it, leaving out a
workspace that is no longer on disk. An app that deletes a workspace calls `serving.forget_recent(spec, path)` for each
path it deletes — a folder takes every workspace inside it off the list too — so a file made again at that path is not
listed as opened. When the workspace deleted was the one served last, `last-workspace` is forgotten too: a bare
`<name> restart` then serves an empty workspace, as on a first run, never a file made again at that path.

The page lists them with `Portail.mountRecent(element)`, opens one with `Portail.open(path)`, and opens a new empty
workspace — what a bare `<name>` serves — with `Portail.openEmpty()`:

| the page asks | the server answers |
| --- | --- |
| `GET api/recent` | `{"recent": [{"path", "opened", "title"}]}`, most recent first |
| `POST api/open` `{"path"}` | `{"path", "title", "pid", "log"}`, then launches `<name> restart <path> --port <its port> --background` |
| `POST api/open` `{"empty": true}` | `{"pid", "log"}`, then launches `<name> restart --empty --port <its port> --background` |
| `GET api/open-elsewhere` | `{"choice"}`: `stop`, `keep` or `ask` (nothing kept) |
| `POST api/open-elsewhere` `{"choice"}` | keeps it in `open-elsewhere.json`; another word is refused |

- `title` is what the file calls its workspace: the `title` under the workspace key, read without building anything
  (`serving.workspace_title`), `""` when the file gives none and for a folder. The page names a workspace by it, else
  by its file's name (`Portail.workspaceName`): in the list, in the wait after a click and in the question below.
- The path is whole (`/…` or `~/…`) and names something that exists; anything else is refused with the reason.
- A workspace another server of the app shows already is not served twice: the answer is `{"path", "title",
  "url", "can_stop"}`, nothing is launched and the tab goes to that server.
- That tab leaves its own server with no tab, so first it asks: **Stop this `<name>` (port N) when you go there?**
  *Keep it running* goes and leaves it running, *Stop it and go* stops it as ⏻ does, Esc stays here. With
  *Remember my choice* ticked, the answer is kept for the app in `open-elsewhere.json` and followed without asking;
  the list then says it, with an *Ask me again* that forgets it. A server that runs inside another program
  (`can_stop` false) is kept and nothing is asked.
- The workspace shown here is refused, and so is a server that runs inside another program (as ⏻ and ↻ are).
- The tab shows `<name> is opening <file>…` and reloads once the new server answers; if none does, it names the log.
- `<name> restart --empty --port N` stops the server on N (the default port when none is named) and serves a new
  empty workspace there. A never-saved workspace it stops keeps its work, as every stop keeps it, for a later bare
  `restart` to continue; the empty one served is a new one. A path and `empty` asked together are refused.

An app that gives its workspace a file while it is served (a first Save) calls `serving.remember(spec,
f"file:{path}")`, which lists it too.

## Where things are

- The registry and the remembered workspace: `~/.<name>/` (`servers/<port>.json`, `last-workspace`,
  `recent-workspaces.json`, `unsaved-workspaces.json`, `open-elsewhere.json`), or the app's `AppSpec.state_folder`.
- A background server's log: `$LOGGAIR_DIR/<name>.log`; the page's ↻: `$LOGGAIR_DIR/<name>-restart.log`, both named
  in full in what is printed.
