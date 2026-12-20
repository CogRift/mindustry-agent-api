# Agent API TTY client

`agent-tty` is a Python 3 standard-library client for the Mindustry 160.5 Agent API. It sends compact JSON over one HTTP POST per command and prints only the response payload by default (not the transport envelope). It is designed to reduce the text an agent must emit for each call and to combine sequential operations into one tool invocation with batch mode.

## Setup

```sh
chmod +x scripts/agent-tty.py
# install once in PATH: /usr/local/bin/agent-tty -> repository script
agent-tty ping
```

Authentication is read from `~/.local/share/Mindustry/mods/mlogly-agent/agent.token`; if that file is missing or empty, `AGENT_TOKEN` is used. Missing credentials produce a clear error and exit 2. The token is never printed. Set `AGENT_API_URL` to override the default `http://127.0.0.1:8769/api/v1/agent`.

## Modes

- One-shot: `agent-tty procs`. Compact JSON payload on success; error JSON and exit 1 on API/command error; network failure exit 2.
- Batch: `printf 'ping\nprocs\nstate 8163828\n' | agent-tty --batch`. Reads stdin to EOF, skips blank/comment lines, executes sequentially, emits one compact JSON object per line, and exits 1 if any command fails. A single Local Commander invocation can therefore carry several API operations without spawning curl per operation.
- REPL: `agent-tty --repl`; `help`, `reconnect`, `exit`/Ctrl+D; Ctrl+C interrupts the current command. Uses Python `readline` history when available.
- Output flags: `--raw` prints the full response envelope; `--pretty` indents JSON; `--quiet` suppresses output and preserves exit status; `--timeout SECONDS` sets the HTTP timeout (default 10); `--help` prints usage.

## Command aliases

| Command | Agent API operation |
|---|---|
| `ping`, `caps`, `ver`, `procs`, `cmds` | `core.ping`, `core.getCapabilities`, `core.getVersion`, `processors.list`, `commands.listCommands` |
| `state ID`, `topo ID`, `vars ID`, `caps ID` | `processors.getState`, `processors.getTopology`, `processors.getVars`, `processors.getCapabilities` |
| `pause ID`, `resume ID`, `restart ID`, `stop ID` | matching `processors.*` operation |
| `setvar ID NAME VALUE` | `processors.setVar`; VALUE parsed as JSON scalar when possible |
| `validate COMMAND...` | `commands.validateCommand` |
| `readcell PID MEMORY_ID ADDRESS`, `writecell PID MEMORY_ID ADDRESS VALUE` | `memory.readCell`, `memory.writeCell` |
| `readbank PID MEMORY_ID_OR_LINK ADDRESS`, `writebank PID MEMORY_ID_OR_LINK ADDRESS VALUE` | `memory.readBank`, `memory.writeBank` |
| `obj ID` | `objects.getState` for `building:ID` |
| `trace SESSION_ID [LIMIT]` | `debug.getTrace` |
| `build ID CODE_OR_@FILE` | `build.buildBlock` preview (`commit=false`) |
| `patch ID CODE_OR_@FILE` | fetches current AST/revision, prepends the supplied code as a line patch preview; never commits |
| `ast ID` | `build.getProgramAst` |
| `patchast ID JSON_OR_@FILE` | fetches current AST/revision and previews supplied `astOperations`; never commits |
| `raw OP PAYLOAD_JSON` | arbitrary operation and payload |

A line beginning with `{` is accepted as a full JSON request containing `op` and optional `payload`. File arguments beginning with `@` are read as UTF-8 paths. `build`, `patch` and `patchast` are preview-only for safety; commit mutations should use `raw` with the current revision and required idempotency metadata. Memory aliases take processor and memory IDs (or a link name for bank operations), not tile coordinates: this matches the provider's current memory operation schema. `readcell` requires a valid cell ID/link and is not guaranteed to exist on every processor.

## Character-count comparison

Measured on this host with the current API URL, 43-character token, a fixed 36-character request ID and compact JSON. Curl length includes URL, headers, bearer token, shell quoting and body. Client length is the literal invocation from the repository root. These are character counts, not tokenizer token counts.

| Operation | Full curl (chars) | TTY invocation (chars) | Saved (chars) |
|---|---:|---:|---:|
| ping | 273 | 25 | 248 (90.8%) |
| procs | 279 | 26 | 253 (90.7%) |
| state 221 | 300 | 30 | 270 (90.0%) |
| vars 221 | 299 | 29 | 270 (90.3%) |
| cmds | 285 | 25 | 260 (91.2%) |
| validate `set x 1` | 304 | 39 | 265 (87.2%) |
| readcell | 325 | 41 | 284 (87.4%) |

Batch mode accepts several commands in one stdin stream, so the agent issues one tool invocation for multiple API operations instead of one tool invocation per operation. Responses are compact JSON payloads; use `--raw` only when the full envelope is needed. The character comparison is an input-side estimate; response savings depend on operation payload size and are not represented as a fixed percentage.

## Constraints and verification

- Uses only Python standard library (`urllib`, `argparse`, `json`, `readline` when available).
- Batch executes sequentially. Do not parallelize curl or client processes under Local Commander; its command cgroup has `pids.max=32`.
- No WebSocket transport in this CLI; `trace` uses HTTP `debug.getTrace`.
- A valid memory cell, debug session, and processor ID must already exist for those commands.
- `state 221` and `vars 221` are intentionally included in the live test: on the current map processor 221 no longer exists, so both correctly return `PROCESSOR_NOT_FOUND`. Current live processor IDs are discovered with `procs`.
- Mock HTTP tests cover one-shot, batch, REPL, raw, pretty, help, invalid command exit 1, missing token exit 2, and token redaction. Live 160.5 checks cover ping, processor listing/state/vars/topology, command listing/validation, memory-bank read, batch and REPL.



## Gradle test execution constraints

The full `./gradlew clean test` run is blocked in the Local Commander execution cgroup by the native process/thread limit (`pids.max=32`). This is an environment BLOCKED result, not a test failure. Focused JUnit run for `AgentApiV1Test` and `AgentOperationSchemaCatalogTest` passed 29/29 after the `world.query.links` change. Use a constrained JVM and Gradle worker configuration when retrying: `JAVA_TOOL_OPTIONS="-Xss256k -XX:ActiveProcessorCount=2"`, `./gradlew test --no-daemon --max-workers=1`.

Focused tests cover schema validation for `world.edit.place/destroy/commit`, `world.place.*`, `config.set`, `config.setBatch`, and the link descriptor shape; the live Stage 2/3 sandbox checks cover mutation behavior. The `world.query.links` descriptor test covers the stable link-type shape; actual Mindustry Building graph traversal requires the live game-thread sandbox.

## Gradle build workaround

Gradle build blocked by Local Commander cgroup pids.max=32. Workaround: run `./gradlew jar` from user terminal manually. Auto-install hook needs manual verification: touch source, run gradlew jar, check JAR md5 in `~/.local/share/Mindustry/mods/` changed.
