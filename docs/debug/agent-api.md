# Debug bridge and Agent API

## Role and transport

Agent API is the stable structured debugging/control contract. The browser communicates through a local CLI shell API. Transport: HTTP for request/response operations; WebSocket for live trace/state/event streams. Compiler and Agent API share domain contracts but remain separate service layers.

The Mindustry mod that modifies the in-game editor is deferred to the final ROADMAP phase. Protocol contracts are defined before its implementation.

## HTTP operations — mandatory MVP

1. list processors and read processor state;
2. read/write memory cell;
3. read/write memory bank;
4. get/set processor variables;
5. get/set supported object state;
6. stop processor;
7. pause processor;
8. restart processor;
9. retrieve execution trace/history with bounded pagination;
10. build/upload block/program structure to a processor;
11. list all available commands and argument metadata;
12. validate a concrete command;
13. create debug session, negotiate capabilities and inspect operation status.

All are MVP requirements, not optional future enhancements.

## WebSocket event stream

Processor state and heartbeat; task and task-instance state; segment handoff/Yield; memory/variable watch updates; trace events; watchdog and recovery events; long-running operation progress. Events carry sequence numbers. Reconnect reports the last accepted sequence and the server either replays retained events or declares an explicit gap.


## Wire envelope — PROPOSED

Agent API is transport-agnostic. HTTP is used for request/response; WebSocket carries push events and subscriptions. All transports use the same versioned logical message contract.

Request:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "op": "memory.readCell",
  "payload": {
    "processorId": "processor-id",
    "logicalMemoryId": "memory-id",
    "index": 12
  },
  "meta": {
    "timeoutMs": 5000,
    "idempotencyKey": "optional-write-key",
    "clientVersion": "ide-version"
  }
}
```

Response:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "status": "ok",
  "payload": {},
  "error": null
}
```

Error response:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "status": "error",
  "payload": null,
  "error": {
    "code": "UNSUPPORTED_OP",
    "message": "Operation is not supported",
    "details": {},
    "retryable": false
  }
}
```

Allowed response status values: `ok`, `error`, `partial`. Every response echoes requestId and apiVersion, and carries provider/game/mod identity and schema revision either in payload or standard metadata.

Push event:

```json
{
  "apiVersion": "1.0",
  "event": "debug.trace",
  "payload": {},
  "sequence": 123
}
```

Every operation has a unique requestId. Unknown op returns `UNSUPPORTED_OP` with `retryable:false`. Unsupported major apiVersion returns `UNSUPPORTED_API_VERSION` before partial execution.

## Namespaces and MVP operations — PROPOSED

| Namespace | MVP operations | Extension operations |
|---|---|---|
| core | ping, getCapabilities, getVersion | provider health and versionChanged subscription |
| commands | listCommands, getCommandArgs, validateCommand | subscribeCommandChanges |
| memory | readCell, writeCell, readBank, writeBank | bulkRead, bulkWrite, watchMemory |
| processor | listProcessors, getState, getVars, setVar, pause, resume, restart, stop | step, trace, getInstructionCount |
| debug | getState, getTrace, createSession, getOperationStatus | subscribeTrace, setBreakpoint |
| build | buildBlock | destroyBlock, buildProgram, patchProgram |

This namespace list complements, and does not reduce, the mandatory MVP operation inventory at the top of this document. The broader runtime operation catalogue remains in the compiler/runtime contracts.

## Capability discovery

Client calls `core.getCapabilities` before using optional operations. The response includes:

- supported apiVersions;
- namespaces and operation IDs with request/response schema references;
- provider/game/mod identity and schema version;
- processor kinds/capabilities;
- limits such as maxTraceEvents, maxBulkRead and maxTimeoutMs;
- operation deprecation metadata.

Client invalidates its cached capabilities when provider/game/mod identity or schema revision changes, including on `core.versionChanged`.

## Idempotency, timeouts and retry policy

- `meta.idempotencyKey` is mandatory for every write/mutation operation (including writeCell, writeBank, setVar, buildBlock and destroyBlock).
- Provider stores idempotency results for the advertised `idempotencyTtlMs` and returns the cached result for a duplicate key within the TTL.
- Read operations are naturally idempotent; a key is optional.
- Server enforces `meta.timeoutMs` as the upper bound. It may return `TIMEOUT` or `partial` with progress/partial result.
- A mutation timeout is an ambiguous outcome, not proof of failure. Client queries operation status using the same requestId/idempotencyKey before deciding whether to submit another operation; blind write retries are forbidden.
- `retryable` is advisory for transport/provider errors. Validation and unsupported-operation errors are non-retryable.

## Backpressure, ordering and subscriptions

- Push events carry a monotonically increasing sequence in their stream scope.
- A sequence gap is explicit. Client requests the missing range via the relevant history operation (e.g. `debug.getTrace(fromSequence)`) or receives an explicit unrecoverable-gap marker.
- Subscribe operations return a `subscriptionId`; client must call the namespace's unsubscribe operation when the relevant consumer closes.
- Provider may return `BACKPRESSURE` with `retryable:true` and `details.retryAfterMs`; client must respect retryAfterMs and avoid unbounded buffering.

## Command validation

`commands.validateCommand` is authoritative on provider/mod side. Example response:

```json
{
  "valid": true,
  "normalized": {"op": "ucontrol", "args": ["move", "0", "0", "1", "0", "0"]},
  "effects": ["nonIdempotentWrite"],
  "cost": 1,
  "effectSchemaVersion": 1,
  "commandRegistryVersion": "game-mod-schema"
}
```

IDE does not hardcode command instruction schemas, effect classes or cost. These values come from the active provider's command registry and must be version-consistent with compilation.

## Versioning

- `apiVersion` is major.minor. Major versions are incompatible; minor versions add optional fields or operations.
- Every request, response and event carries apiVersion.
- Client and provider negotiate through `core.getCapabilities`; incompatible majors fail before any state mutation.
- Operations may be marked deprecated in capabilities and remain supported for at least one major-version cycle.
- gameVersion, modVersion and provider schema revision are always reported; capability cache is invalidated on change.

## Memory and variables

Read/write request names processor, logicalMemoryId or concrete link ID, kind and address index. Bounds come from provider schema (cell 0–63, bank 0–511 in current baseline). Writes report observed old/new values where supported.

Variables use stable symbol or native name and processor target. Native Object results return typed descriptors/session-scoped object IDs, never raw pointers. Get/set must report unsupported variables, non-writable symbols and stale object IDs.

## Object state

Object operations declare object identity, field/property and expected revision. Only provider-exposed writable properties may be modified. Stale revision and invalid field return structured errors.

## Processor control

stop terminates execution but does not imply clearing memory; pause suspends according to game-side capability; restart follows actual game semantics. API reports observed status only after game confirms it.

## Build block

Accepts a validated structured block/program representation and target processor. Result includes accepted/rejected, generated/normalized MLOG if available, required links, instruction count and diagnostics. **OPEN:** whether “build block” replaces full processor program or updates a bounded structure; destructive replacement semantics must not be assumed.

## Trace schema

sequence, processorId, taskId, taskInstanceId/threadId, segmentId, programCounter/instructionIndex, tick/timestamp, commandId, eventType and optional memory/variable/object refs. Trace storage is bounded by an explicit user retention policy; dropped spans and backpressure are visible.

## Security

CLI host binds to loopback by default; session token is scoped and not stored in VFS. Validate browser Origin, restrict write operations, audit mutating actions, and do not expose arbitrary network proxy or unrestricted filesystem access. LAN access requires explicit pairing and is OPEN.

## Versioning

Major API version for breaking changes; minor for additive optional fields/operations. Every message carries provider/game/mod identity. Unsupported operation returns required version/capability.


## Transport adapters and endpoint

- HTTP/JSON MVP endpoint: `POST /api/v1/agent` with the request envelope in the body.
- WebSocket uses the same logical envelope for requests and push events; it is intended for subscriptions, trace streams and state changes.
- Core API semantics do not depend on transport. Adapters expose request/response and event subscription primitives.

## Security and token flow

- CLI host binds to loopback by default. The provider creates a scoped session token at startup and delivers it to IDE via an approved local channel (local file or negotiated local port); it is not stored in project VFS.
- Browser Origin is validated. Mutating operations are capability-authorized and audited.
- LAN access requires explicit pairing and a scoped token; arbitrary network proxy and unrestricted filesystem access are not exposed.
- Rate limits are provider-side; excess returns `RATE_LIMITED` with retry metadata.


## PROPOSED: namespaced Agent API v1 wire contract

This extends the accepted host API role with a concrete versioned envelope. The full namespace operation inventory is normative for this proposed v1 contract; it does not remove any mandatory MVP operation listed above.

### Request, response and event envelopes

Request:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "op": "commands.validateCommand",
  "payload": {},
  "meta": {
    "timeoutMs": 5000,
    "idempotencyKey": "optional-for-reads-required-for-writes",
    "clientVersion": "ide-version",
    "sessionId": "optional-session-id",
    "target": "optional-processor-or-runtime-target"
  }
}
```

Response:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "status": "ok",
  "payload": {},
  "error": null
}
```

Allowed status values are `ok`, `error`, `partial`. An error includes `code`, `message`, optional structured `details` and `retryable`. Events use `apiVersion`, `event`, `payload` and monotonically increasing `sequence`.

### Namespace operation catalog

| Namespace | MVP operations | Extension operations |
|---|---|---|
| `core` | `ping`, `getCapabilities`, `getVersion`, `getOperationStatus` | `versionChanged` event, operation cancellation |
| `processors` | `list`, `getState`, `getVars`, `setVar`, `pause`, `resume`, `restart`, `stop` | `step`, `trace`, `getInstructionCount` |
| `commands` | `listCommands`, `getCommandArgs`, `validateCommand` | `subscribeCommandChanges`, `unsubscribeCommandChanges` |
| `memory` | `readCell`, `writeCell`, `readBank`, `writeBank` | `bulkRead`, `bulkWrite`, `watchMemory`, `unwatchMemory` |
| `objects` | `getState`, `setState` for provider-exposed fields | property discovery and revision inspection |
| `debug` | `createSession`, `getState`, `getTrace` | `subscribeTrace`, `unsubscribeTrace`, `setBreakpoint` |
| `build` | `buildBlock` | `destroyBlock`, `buildProgram`, `patchProgram` |

The mandatory MVP inventory above remains binding, including object state, bounded history, processor lifecycle, command metadata and validation, build/upload, session creation, capabilities and operation status. Unknown operations return `UNSUPPORTED_OP` with `retryable=false`.

### Capability discovery

The client calls `core.getCapabilities` before optional operations. The result declares `supportedVersions[]`, supported namespace operations, `limits` (`maxTraceEvents`, `maxBulkRead`, `maxTimeoutMs`, `idempotencyTtlMs`), `gameVersion`, `modVersion`, provider identity and schema revision. A Mlogly target implementing wall-clock wait advertises `clock.second.monotonic-wall`. A `core.versionChanged` event invalidates cached capabilities.

### Idempotency, timeout and backpressure

- `meta.idempotencyKey` is mandatory for mutations. The server stores completed write outcomes for at least the advertised TTL; duplicate keys return the original result without re-execution.
- Reads are naturally idempotent; the key is optional.
- Mutation timeout is ambiguous. The client calls `core.getOperationStatus` before retrying; it never blindly repeats a write.
- Server returns `TIMEOUT` or `partial` with operation identity/progress when it cannot complete within `meta.timeoutMs`.
- Push subscriptions return `subscriptionId`; disconnecting a panel requires unsubscribe.
- Event sequence gaps are recovered from retained history or reported as an explicit retention gap.
- Backpressure returns `BACKPRESSURE`, `retryable=true` and `details.retryAfterMs`; rate limiting returns `RATE_LIMITED` with a retry hint.

### Command validation and versioning

`commands.validateCommand` reads the active command registry and returns normalized operation/arguments, validity, effect class(es), effectSchemaVersion, estimated cost and required capabilities. Invalid arguments include `argIndex`, expected type and allowed values where available.

`apiVersion` uses major.minor: major versions are incompatible; minor versions are additive. A major mismatch returns `UNSUPPORTED_API_VERSION` before partial mutation. HTTP/JSON is the MVP request/response transport at POST `/api/v1/agent`; WebSocket carries the same versioned event envelope.

The local Agent token is scoped, excluded from VFS/logs, and authorized by namespace/capability. The CLI host binds to loopback by default and validates browser Origin. LAN use requires explicit pairing and transport protection.
