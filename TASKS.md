# portail — backlog

Open work for this project. Cross-cutting / multi-project initiatives live in the
workspace root `TASKS.md`. Completed items are not archived here — git history is the record.

- [ ] **Hoist `LLMSafeMCPServer` into liquifai** @low — `portail/mcp.py` holds one of several copies of the class in
  the workspace's MCP servers (root `TASKS.md`). Done: `portail.mcp` imports it from liquifai and
  `docs/architecture.md` §15 says so.
- [ ] **A stop signals every listener on the port NUMBER, whatever address it is bound to** @low @bug —
  `serving.pids_listening(port)` answers the pids of every listener on the port, so with one listener on 127.0.0.1
  and another on 0.0.0.0 a stop of the first also SIGTERMs the second (`serving.stop_port`). Done: only the pids
  whose listening address is the server's own are kept (`lsof -iTCP@<host>:<port>` alone is not enough: it still
  matches every listener when the server is on 0.0.0.0), with a test of two listeners on one port in
  `tests/test_pids_listening.py`.
