# Agent API v1 — implementation candidate

**Status: implementation candidate; ADR-0015 remains PROPOSED.** This implementation is not yet a release claim. The contract still requires owner review and the integration gaps below remain explicit.

## Target and transport

- Mindustry v8 build 160.5, strict runtime gate.
- Java 17 bytecode; provider version 0.3.0.
- A small in-editor bridge is installed on Mindustry's built-in LogicDialog through an additive shown-listener; it exposes provider state, native assembler validation and clipboard export without executing code or replacing the editor canvas.
- HTTP JSON endpoint: `POST /api/v1/agent`.
- WebSocket endpoint: `ws://127.0.0.1:<ephemeral-port>/api/v1/events`, published by bootstrap and Agent capabilities.
- Existing bootstrap endpoints remain available under `/api/bootstrap/v0.1`.
- WebSocket authentication uses the `mlogly-agent.v1` and `mlogly-agent-auth.<token>` subprotocols; credentials are not placed in the URL. Loopback Origin and Host checks are enforced. Max 16 connections and 16 subscriptions per connection.
- Listener binds only to `127.0.0.1`. Every API request requires Bearer authentication.
- Browser CORS is restricted to exact loopback origins: `localhost`, `127.0.0.1` and `::1` over HTTP(S). No wildcard origin is emitted.
- Request body limit: 1 MiB. JSON parser enforces nesting depth, duplicate-key rejection and finite numeric values.

## Implemented operation families

| Namespace | Operations |
|---|---|
| core | `ping`, `getCapabilities`, `getVersion`, `getOperationStatus` |
| processors | `list`, `getState`, `getCapabilities`, `getTopology`, `getVars`, `setVar`, `pause`, `resume`, `restart`, `stop` |
| commands | `listCommands`, `getCommandArgs`, `validateCommand` |
| memory | `readCell`, `writeCell`, `readBank`, `writeBank` |
| objects | `getState`, `setState` (currently only `Building.enabled`) |
| debug | `createSession`, `getState`, `getTrace`; WebSocket: `subscribeTrace`, `subscribeState`, `unsubscribeTrace`, `unsubscribeState` |
| build | `buildBlock`, `patchProgram` (preview-first, optimistic revisions, idempotent commit) |
| schematics | `inspectBase64`, `importBase64`, `exportBase64` (native `.msch`, bounded, preview-first, explicit/idempotent commit) |

All world-facing operations are marshalled onto the Mindustry application thread. The HTTP handler does not access mutable processor/world state directly.

## Runtime-derived command schema

The provider enumerates native `LStatements` and mod parsers at runtime. Built-in statement descriptors are derived from the exact game classes and their exposed fields/defaults. Mod parsers without a public argument schema are advertised as discovered but schema-incomplete; they are not falsely represented as fully typed.

Validation uses `LAssembler.read/assemble` from the running game. It does not use an IDE-maintained command table. Exact dynamic semantic validation that depends on a world, processor links, privilege or target state still needs dedicated validation cases.

## Mutation safety

- Every mutation requires `meta.idempotencyKey`.
- Reuse of the same key with the same operation/payload returns the original retained outcome.
- Reuse with a different operation/payload is rejected as `IDEMPOTENCY_CONFLICT`.
- The mutation journal is persisted atomically in the mod config directory, bounded to 1024 entries / 8 MiB and retained for five minutes. A persisted RUNNING mutation is restored as ABORTED and is never automatically re-executed; if the outcome is uncertain, clients must reconcile live game state before retrying. Corrupt journal data fails provider startup closed.
- Debug sessions are tracked in-memory, limited to 128 concurrent IDs, and expire after 30 minutes. Debug trace/state operations require a live `meta.sessionId`. Provider restart invalidates all sessions.
- A request timeout returns a partial operation identity. The caller must query `core.getOperationStatus` and must not blindly retry.
- Program replacement is a preview unless `commit=true` is set. Commit requires `expectedProgramRevision`; a stale revision is rejected.

## Trace semantics

Mindustry v160.5 does not expose a public per-instruction observer through the vanilla processor API. The provider therefore exposes a bounded, application-update sampled trace with sequence numbers and explicit `coverage: sampled` metadata. A 5000-event ring buffer supports `afterSequence` replay while events remain retained; clients receive `debug.trace.gap` when their cursor predates the oldest retained event. WebSocket subscriptions publish `debug.trace` or `debug.state` events and expire with their debug session. The trace observes program-counter/enabled-state changes; it is not instruction-complete and must not be used to infer unobserved instructions.

## Explicitly not implemented in this candidate

- Durable event retention/replay across provider restarts; current 5000-event ring is in-memory only.
- Per-instruction trace instrumentation or exact instruction history.
- Rich typed schemas and authoritative semantic validators for every mod-defined MLOG parser.
- Full object-property catalog for all Mindustry/modded object types; current versioned schemas cover Building and Unit, with only `Building.enabled` writable.
- A full structured program AST/semantic patch API; current `build.patchProgram` provides bounded line edits, optimistic revision checks, native assembler validation and preview-first commit.
- Durable debug-session restoration: sessions remain intentionally runtime-scoped because their processor/object bindings are invalidated by world reloads and provider restarts.
- Durable WebSocket event retention across provider restarts; current slow-client isolation uses bounded outbound queues and explicit gap/backpressure signals.
- Full IDE/Logic Editor synchronization and structured editor-document round-tripping; current in-editor bridge exposes provider status, native validation and copy/export only.
- Compiler, RTOS, Worker orchestration, VFS/IDE and firmware pipeline.

These are release blockers for the final ROADMAP exit; they are not hidden by capability advertising.
