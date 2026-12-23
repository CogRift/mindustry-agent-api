# Debug bridge and Agent API

## Role and transport

Agent API is the stable structured debugging/control contract. The browser communicates through a local CLI/Agent host API. HTTP is used for request/response; WebSocket is used for live trace/state/event streams. Compiler domain contracts and Agent API transport/service contracts remain separate.

The game-side Agent/runtime and a narrow non-invasive LogicDialog bridge exist. Full in-editor command discovery, typed editing, and live synchronization remain part of the final ROADMAP integration phase; the current bridge does not claim that broader integration is complete.

## Deployment modes and server authority

The mod and Agent API provider are **client-side**. The provider remains on the client in every deployment mode; it is not installed or started on a dedicated server. On a remote client, reads use the client's synchronized world view and writes must use Mindustry's normal client-to-server request path. Direct `Tile`/`Building`/processor mutation is not a valid remote write path.

| Deployment mode | Provider | Read operations | World/config/program writes |
|---|---|---|---|
| Singleplayer | Local client | Local world | Local server authority; native requests execute in-process |
| Hosted (client is host) | Host client | Host world | Native requests execute through the local server authority |
| Dedicated server, mod only on client | Client only | Synchronized client world | Build plans and supported config/rotation requests are sent to server; server permissions/rules decide whether they apply |
| Remote client, mod only on client | Client only | Synchronized client world | Same as dedicated; no client-side authority is assumed |

### Server-authoritative write paths (Mindustry 160.5)

- Placement/destruction/replacement: enqueue native `BuildPlan` entries on the local player's builder unit. `NetClient.sync()` transmits `unit.plans()` in `Call.clientSnapshot(...)`; `NetServer.clientSnapshot()` validates each plan with `Administration.allowAction()` using `placeBlock` or `breakBlock` before applying it. These operations are asynchronous; Agent responses describe submitted plans, not confirmed world changes.
- Building configuration: `Call.tileConfig(Player, Building, Object)`. The server packet handler substitutes the authenticated `NetConnection.player` and calls `InputHandler.tileConfig`, which checks interaction and the server's `configure` action policy.
- Rotation: `Call.rotateBlock(Player, Building, boolean)`. The server path checks interaction and the `rotate` action policy.
- Logic processor source: send `LogicBlock.compress(source, processor.relativeConnections())` through `Call.tileConfig`; do not call `LogicBuild.updateCode()` directly on a remote client.
- Builder queue management: `build.plan.get` reads the local builder unit's queue; `build.plan.pause` / `resume` toggle `Unit.updateBuilding`; `build.plan.edit` replaces one indexed `BuildPlan`; `build.plan.clear` clears the queue and active build. `NetClient.sync()` includes both `updateBuilding` and the plan queue in `Call.clientSnapshot`, and `NetServer.clientSnapshot()` applies both. Responses report local submission; remote server state is synchronized on the next client snapshot.
- `Call.setTile(Tile, Block, Team, int)` and `Call.removeTile(Tile)` are server-to-client notifications in this build, not client-to-server write APIs. Do not use them to implement remote placement/destruction. `Call.constructFinish` and `Call.deconstructFinish` are likewise not client request APIs.

### Dedicated-server operation status

| Operations | `works_on_dedicated` | Notes |
|---|---|---|
| `world.edit.place`, `world.edit.destroy`, `world.edit.modify`, `world.edit.setRotation`, `world.edit.commit`, `world.edit.selectionDelete`, `world.place.line`, `square`, `circle`, `conveyorAuto`, `conveyorAuto.commit`, `powerConnect`, `bridge`, `connect`, `confirm`, `cancel` | partial | Place/break/replace plans use the server-validated builder-plan sync path; configuration and rotation use native request packets. Requires a live local player controlling a builder for plan operations. `world.place.connect` remains deferred for logic mode; conveyor auto-routing limitations remain. Server rules/admin/sandbox permissions still apply. Dedicated live test remains OPEN. |
| `config.set`, `config.setBatch`, `world.edit.setConfig`, `world.place.setDirection` | partial | Uses `Call.tileConfig`/`Call.rotateBlock`; server checks interaction and action permissions. Dedicated live test remains OPEN. |
| `build.buildBlock`, `build.patchProgram`, `build.patchProgramAst` | partial | Source is sent as native LogicBuild config through `Call.tileConfig`; requires a valid player interaction/config permission. Dedicated live test remains OPEN. |
| `build.plan.get`, `build.plan.pause`, `build.plan.resume`, `build.plan.edit`, `build.plan.clear` | partial | Operates on the local player's builder unit; queue and `updateBuilding` are included in `Call.clientSnapshot` and applied by the server. Requires a live builder player unit. Dedicated live test remains OPEN. |
| `world.query.*`, `resources.*`, `player.list`, `player.get`, `chat.messages`, snapshot reads | yes (client view) | Reads are from the synchronized client world/state; this does not imply server-side privileged visibility. |
| `player.moveTo`, `player.respawn`, `player.damage`, `player.possess`, `player.unpossess`, `unit.command`, `unit.control`, `unit.controlMultiple`, `chat.send`, `chat.sendServer`, snapshot acknowledgements | partial / unverified | These paths have not all been audited for remote-client packet direction and server permission handling. Do not claim dedicated support until each operation has a verified client→server path and live test. |
| `editor.*`, privileged world-processor operations, `admin.*` | no / restricted | Editor-only operations require editor context. Admin/privileged operations require the corresponding server-side player permission; a client-local token is not an admin grant. |

A client-side successful API dispatch is not proof of server acceptance. For build plans, report submission as pending until synchronized world state confirms the result. A missing change after synchronization is a server rejection or unresolved pending operation, not a successful write.

## HTTP operations — mandatory MVP

The following capabilities remain mandatory in MVP; namespace grouping does not reduce this list:

1. List processors and read processor state/capabilities/topology.
2. Read/write memory Cell and Bank.
3. Get/set processor variables.
4. Get/set supported provider-exposed object state.
5. Stop, pause, resume and restart processors.
6. Retrieve execution trace/history with bounded pagination.
7. Build/upload block/program structures to processors and inspect build outcome.
8. List all available commands and argument metadata.
9. Validate a concrete command against the active game/mod registry.
10. Create a debug session, negotiate capabilities and inspect long-running operation status.

## Agent API v1 wire contract

**Status: IMPLEMENTED for the operations listed as IMPLEMENTED below.** The running implementation and `AgentOperationSchemaCatalog` are authoritative. `core.getCapabilities` publishes the exact per-operation payload/response JSON Schemas, transport, mutation mode, session requirement and game-thread requirement; clients should consume `operationSchemas` rather than infer schemas from this summary. The contract is versioned independently from compiler-domain contracts.

### Request envelope

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "op": "commands.validateCommand",
  "payload": {},
  "meta": {
    "timeoutMs": 5000,
    "idempotencyKey": "required-for-mutations",
    "clientVersion": "ide-version",
    "sessionId": "optional-session-id",
    "target": "optional-processor-or-runtime-target"
  }
}
```

### Response envelope

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "status": "ok",
  "payload": {},
  "error": null,
  "meta": {
    "providerId": "provider-id",
    "gameVersion": "game-version",
    "modVersion": "mod-version",
    "schemaRevision": "schema-id",
    "delta": {
      "snapshotId": "uuid",
      "since": "previous-snapshot-uuid",
      "events": [],
      "tags": {},
      "chat": [],
      "displays": [],
      "hasMore": false,
      "bootstrapRequired": false
    }
  }
}
```

Allowed `status` values: `ok`, `error`, `partial`. On error, `error` contains `code`, `message`, optional structured `details` and `retryable`. A partial response contains the completed portion plus a structured operation/continuation identity.

For every status=ok HTTP response except snapshot.create, meta.delta is present. When meta.since is absent, meta.delta is null, meta.bootstrapRequired is true, and meta.bootstrapHint instructs the client to call snapshot.create with includeFull:true. Error responses omit meta.delta and never advance the snapshot cursor. Existing operation payload shapes remain unchanged.

### Delta snapshot

- HTTP is stateless: send meta.since with the last snapshotId; the response delta echoes it in since and returns a new snapshotId. Persist the new ID and send it on the next request.
- WebSocket connections retain lastSnapshotId per connection. An explicit meta.since overrides the connection cursor; otherwise the stored cursor is used and advanced after each successful response.
- meta.events selects event types; omitted means events: []. meta.tags selects registered tags only. Unknown tags are ignored and listed in meta.warnings.
- chat always contains new chat messages after the cursor. displays contains changed display metadata only; framebuffer pixels remain available through display.getPixels.
- No full-world data is emitted as a delta. A client without a cursor must explicitly bootstrap with snapshot.create and includeFull:true.


### Event envelope (server → client)

```json
{
  "apiVersion": "1.0",
  "event": "debug.trace",
  "payload": {},
  "sequence": 123,
  "subscriptionId": "subscription-id"
}
```

Event sequence is monotonically increasing within its stream/subscription. A sequence gap is explicit; the client recovers retained events or requests a current snapshot. If retention has expired, the server declares an unrecoverable gap rather than silently pretending the stream is complete.

### Coordinate and identifier spaces

`memory.*` and `world.*` use different addressing spaces; never substitute one for the other:

- `memory.readCell`, `memory.writeCell`, `memory.readBank`, `memory.writeBank` take `(processorId, memoryId, addr)`. `processorId` identifies the processor; `memoryId` identifies the linked memory Cell/Bank (or use the API's `linkName` field). These are IDs, not tile coordinates.
- `world.*` queries take world coordinates `(x, y)` (and operation-specific radius/rectangle bounds). These are tile positions, not processor or memory IDs.

### Namespaces and operations

| Namespace | Operation ID | Transport | Mutation / idempotency | Status |
|---|---|---|---|---|
| world.query | `world.query.tile`, `world.query.blocksInRadius`, `world.query.blocksInRadiusNext`, `world.query.blocksInRect`, `world.query.worldSnapshot`, `world.query.links` | HTTP POST JSON | Read-only; bounded area and cursor TTL 60s | IMPLEMENTED (live verification passed) |
| servers | `servers.list`, `servers.join`, `servers.leave`, `servers.launch`, `servers.stop`, `servers.settings` | HTTP POST JSON | Read for list; admin for lifecycle/settings | PARTIAL (current instance listing only; external lifecycle unsupported) |
| admin | `admin.kick`, `admin.ban`, `admin.runCommand`, `admin.config`, `admin.save` | HTTP POST JSON | Admin | PARTIAL (kick/ban/command/save implemented; config write unsupported) |
| ui.activityPanel | `ui.activityPanel.enable`, `ui.activityPanel.disable`, `ui.activityPanel.toggle`, `ui.activityPanel.status`, `ui.activityPanel.getLog`, `ui.activityPanel.clear` | HTTP POST JSON | Read for status/log; write for visibility/clear | IMPLEMENTED (bounded log + draggable overlay; live pending) |
| editor | `editor.map.load`, `editor.map.save`, `editor.map.new`, `editor.tool.brush`, `editor.tool.symmetry`, `editor.history.undo`, `editor.history.redo`, `editor.query.entities` | HTTP POST JSON | Read for entity query; write for map/tools/history | PARTIAL (entity query implemented; editor mutations unavailable) |
| snapshot | `snapshot.create`, `snapshot.playerChanges`, `snapshot.ack`, `snapshot.listCategories`, `snapshot.attentionDetail` | HTTP POST JSON | Read for create/detail/list; write for ack | PARTIAL (chat/resources/player delta and Agent API block edits; attention/processor hooks open) |
| player | `player.list`, `player.get`, `player.moveTo`, `player.respawn`, `player.damage`, `player.possess`, `player.unpossess` | HTTP POST JSON | Read for list/get/damage; write for moveTo/respawn | PARTIAL (unit possession supported; turret/block open) |
| unit | `unit.list`, `unit.getState`, `unit.command`, `unit.control`, `unit.enemyCommands`, `unit.controlMultiple` | HTTP POST JSON | Read for list/state/enemy commands; write for command/control | PARTIAL (unit possession/control; action coverage incomplete) |
| resources | `resources.block`, `resources.core`, `resources.all` | HTTP POST JSON | Read-only; team core totals aggregate all team cores | IMPLEMENTED (code/schema; live pending) |
| chat | `chat.send`, `chat.messages`, `chat.sendServer` | HTTP POST JSON | Read for messages; write for send/broadcast | IMPLEMENTED (bounded history; live pending) |
| world.place | `world.place.line`, `world.place.square`, `world.place.circle`, `world.place.conveyorAuto`, `world.place.conveyorAuto.commit`, `world.place.powerConnect`, `world.place.connect`, `world.place.setDirection`, `world.place.bridge`, `world.place.confirm`, `world.place.cancel` | HTTP POST JSON | Write; preview/confirm; non-unit acceptance separate | PARTIAL (implemented except deferred logic connect and automatic bridge routing) |
| world.edit | `world.edit.place`, `world.edit.destroy`, `world.edit.modify`, `world.edit.setConfig`, `world.edit.setRotation`, `world.edit.commit`, `world.edit.cancel`, `world.edit.select`, `world.edit.selectionInfo`, `world.edit.selectionCopy`, `world.edit.selectionMirror`, `world.edit.selectionRotate`, `world.edit.selectionSaveToSchematic`, `world.edit.selectionClear`, `world.edit.selectionDelete` | HTTP POST JSON | Mutations are `write`; virtual selection reads are `read`; batch/non-unit edits require preview/commit | IMPLEMENTED (live isolated-area preview/commit verification passed) |
| config | `config.get`, `config.listPossible`, `config.set`, `config.setBatch` | HTTP POST JSON | Read for get/list; write for set/setBatch; batch uses preview/commit | IMPLEMENTED (live setBatch preview/commit and config.get verification passed) |
| display | `display.getContent`, `display.getPixels` | HTTP POST JSON | Read-only; graphical framebuffer required | PARTIAL (pixel capture implemented; text-command decoding/live pending) |
| core | `core.ping`, `core.getCapabilities`, `core.getVersion`, `core.getOperationStatus` | HTTP POST JSON | Read-only; naturally idempotent, key optional | IMPLEMENTED |
| processors | `processors.list`, `processors.getState`, `processors.getCapabilities`, `processors.getTopology`, `processors.getVars` | HTTP POST JSON | Read-only; key optional | IMPLEMENTED |
| processors | `processors.setVar` | HTTP POST JSON | Mutation; idempotency key required | IMPLEMENTED |
| processors | `processors.pause`, `processors.resume`, `processors.restart`, `processors.stop` | HTTP POST JSON | Mutation; idempotency key required | IMPLEMENTED |
| commands | `commands.listCommands`, `commands.getCommandArgs`, `commands.validateCommand` | HTTP POST JSON | Read-only; key optional; semantic validation may be PARTIAL | IMPLEMENTED / PARTIAL |
| memory | `memory.readCell`, `memory.writeCell`, `memory.readBank`, `memory.writeBank` | HTTP POST JSON | Reads idempotent; writes require idempotency key | IMPLEMENTED |
| objects | `objects.getState`, `objects.getSchema` | HTTP POST JSON | Read-only; key optional | IMPLEMENTED |
| objects | `objects.setState` | HTTP POST JSON | Mutation; idempotency key and expected revision required | IMPLEMENTED |
| debug | `debug.createSession`, `debug.getState`, `debug.getTrace` | HTTP POST JSON | Read-only/session creation; key optional | IMPLEMENTED; trace is sampled |
| debug | `debug.subscribeTrace`, `debug.unsubscribeTrace`, `debug.subscribeState`, `debug.unsubscribeState` | WebSocket | Subscription control; key not used | IMPLEMENTED |
| build | `build.buildBlock` | HTTP POST JSON | Preview is read-only; commit requires idempotency key and expected revision | IMPLEMENTED |
| build | `build.patchProgram`, `build.getProgramAst`, `build.patchProgramAst` | HTTP POST JSON | AST/patch preview read-only; commit requires idempotency key and expected revision | IMPLEMENTED |
| schematics | `schematics.inspectBase64`, `schematics.exportBase64` | HTTP POST JSON | Read-only; key optional | IMPLEMENTED |
| schematics | `schematics.importBase64` | HTTP POST JSON | Preview read-only; commit requires idempotency key | IMPLEMENTED |

`PARTIAL` applies to semantic completeness of command validation for custom descriptors without semantic validators or expression-valued arguments the validator cannot resolve. Operation payload/response schemas and per-operation limits are published at runtime by `AgentOperationSchemaCatalog`; the current registry is the normative schema source.

Namespace-qualified operation IDs use `<namespace>.<operation>`. Every implemented operation has a registry entry with exact payload and response JSON Schemas, transport (`http-json` or `websocket`), mutation mode (`none`, `always`, `whenCommitTrue`), mandatory `permissionLevel` (`read`, `write`, `privileged`, `admin`), session-required flag and game-thread flag. These entries are returned in `core.getCapabilities.operationSchemas`; unknown operations return `UNSUPPORTED_OP`. HTTP operations use POST `/api/v1/agent`; WebSocket operations use the authenticated `/api/v1/events` connection and the same logical event envelope. The HTTP server caps request bodies at 1 MiB and binds to `127.0.0.1`. Per-operation schema limits are authoritative in the registry (including Cell address 0–63, Bank address 0–511, setVar name 128, source code 65,536 characters, line patch 128 edits, AST patch 128 operations / 4,096 nodes, trace page 1–1,000).

Unknown operations return `UNSUPPORTED_OP` with `retryable=false`. A major version mismatch returns `UNSUPPORTED_API_VERSION` before partial mutation.

### `processors.setVar` variable-name limit

`processors.setVar` accepts a variable `name` of at most **128 characters**. This is an Agent API request-schema limit only; it is not the MLOG parser's identifier limit. The pinned Mindustry 160.5 parser/assembler accepted MLOG variable names through 1000 characters in the `commands.validateCommand` and `build.buildBlock` probes. For an existing MLOG variable whose name is longer than 128 characters (for example, a long service header), use `buildBlock` to edit the processor program instead of `processors.setVar`. This is an intentional API-layer limitation and must not be presented as a MLOG language limit.

### Capability discovery

The client calls `core.getCapabilities` before using optional operations. The response declares:

- `supportedVersions[]`;
- `namespaces` mapping each namespace to operation IDs and request/response schema references;
- `limits`, including `maxTraceEvents`, `maxBulkRead`, `maxTimeoutMs` and `idempotencyTtlMs`;
- processor kinds and capabilities actually exposed by the active game/provider;
- `gameVersion`, `modVersion`, provider identity and schema revision;
- optional descriptive runtime-clock metadata, if exposed by the provider. When present, it describes rather than changes the language contract and identifies `@second` as a simulation clock with game-tick granularity that pauses with simulation.

The Agent API does not impose a separate wall-clock source or a target-specific Yield instruction. Mlogly waits use vanilla simulation-time `@second`; compiler-generated Yield uses ordinary vanilla MLOG control flow. The provider's capability list describes optional API/provider operations and actual game/processor features only; it does not redefine language execution semantics. A provider must not reject an otherwise compatible target because it lacks a wall-clock timer or a special Yield instruction. Cached capabilities are invalidated on provider/game/mod/schema changes, including `core.versionChanged`.

### Idempotency, timeouts and retry

The mutation journal persists in the mod config directory. It is bounded to 1,024 entries / 8 MiB with a five-minute retention window. Each mutation reservation is atomically saved before dispatch. Completed and failed operations survive provider restarts; any entry recovered in RUNNING state becomes ABORTED with `PROVIDER_RESTARTED` and is never executed again. A corrupt journal fails startup closed. Debug sessions remain ephemeral and must be recreated after restart.


- `meta.idempotencyKey` is mandatory for every mutating operation: memory writes, variable/object writes, processor lifecycle changes, build/destroy/patch and runtime state transitions.
- Provider stores completed write outcomes for at least the advertised `idempotencyTtlMs`; a duplicate key returns the original outcome and does not execute the mutation twice within that retention period.
- Read operations are naturally idempotent; a key is optional.
- A mutation timeout is an ambiguous outcome, not proof of failure. Client calls `core.getOperationStatus` using the same operation identity/requestId/idempotencyKey before deciding whether to submit another operation. Blind write retry is forbidden.
- `retryable=true` is reserved for explicitly transient failures. Validation, stale identity and unsupported-operation errors are not retryable without changing the request.
- When the provider cannot complete before `meta.timeoutMs`, it returns `TIMEOUT` or `partial` with an operation identity and progress; it must not silently discard a completed mutation.

### Backpressure and subscriptions

- Push subscriptions return a `subscriptionId`; closing a panel/client subscription requires the matching unsubscribe operation.
- On a sequence gap, client requests retained trace/event history. If retention has expired, the server reports the exact gap and earliest retained sequence/snapshot.
- Server backpressure returns `BACKPRESSURE`, `retryable=true` and `details.retryAfterMs`; client respects that delay.
- Rate limits return `RATE_LIMITED` with a retry hint.

### Mod command schema extension

Mods that already register an `LAssembler.customParsers` entry can register a typed descriptor with `CommandSchemaRegistry`. Descriptors include stable syntax identity, owner, category, argument types/defaults/enums/ranges, arity, processor capabilities, schema revision and an optional semantic validator. Parser registration remains owned by the originating mod. A parser with no descriptor remains schema-incomplete. If its descriptor omits a semantic validator, `validateCommand` reports `semanticValidationComplete=false`; native parser acceptance does not claim semantic completeness.

### Command validation

`commands.validateCommand` validates against the active game/mod command registry, not an IDE-hardcoded table. A successful response includes valid, normalized operation/arguments, effectClass or effectClasses[], effectSchemaVersion, effectMetadataAvailable, safePointAfter, replayPolicy, cost-model provenance and required capabilities. The v2 mod parser schema API validates parameter types, defaults, enum membership, numeric literal bounds and effect metadata. validateCommand returns typedArgumentValidationComplete, argumentValidationComplete and argumentDiagnostics; expression-valued numeric arguments remain incomplete unless the mod's semantic validator resolves them. Unknown native command effects remain explicitly unclassified; the whole-program assembler instruction count is labelled as such and is not represented as a per-command cost. Invalid responses identify `argIndex`, expected type and allowed values where applicable.

### Versioning, transport and security

- `apiVersion` uses major.minor. Major versions are incompatible; minor versions add optional fields or operations.
- Every request, response and event carries `apiVersion`. Provider rejects incompatible major versions before any partial mutation.
- HTTP/JSON is MVP request/response transport (POST `/api/v1/agent`); WebSocket uses the same logical event envelope for subscriptions.
- Core API semantics depend only on request/response and event abstractions, not HTTP/WebSocket internals.
- Local Agent authentication token is scoped, excluded from VFS/logs and authorized by namespace/capability. CLI host binds to loopback by default, validates browser Origin, audits mutations and does not expose arbitrary network proxy or unrestricted filesystem access. LAN use requires explicit pairing and transport protection.

## Existing domain contracts

### Memory and variables

Read/write requests identify processorId, either memoryId or linkName, and an address. The target must be an actual configured link of that processor; being on the same team and within link range is not sufficient. Bounds come from provider schema (Cell 0–63, Bank 0–511 in the current baseline). Writes report observed old/new values where supported.

Variables use stable symbol/native name and processor target. Native Object results return typed descriptors/session-scoped object IDs, never raw pointers. Get/set reports unsupported variables, non-writable symbols and stale object IDs.

### Object property schemas

`objects.getSchema` accepts `objectType` (`building`, `unit`, `team`, or `content`) or a live `objectId`. Stable object IDs are `building:<id>`, `unit:<id>`, `team:<id>`, and `content:<contentType>:<contentId>`. `objects.getState` returns the same versioned `schemaRevision` plus a `properties[]` list with typed values and explicit `readable`/`writable` flags. The allow-list is pinned to Mindustry 160.5 and its revisions are advertised under `objectSchemaRevisions` in capabilities. Building exposes identity, block, tile, team and health fields plus writable `enabled`; Unit exposes identity, type, world position, team, health and rotation; Team exposes identity, display name, color and live status; Content exposes native content type/ID, name/localized name and provenance. Unit, Team and Content fields are read-only. Only the Building `enabled` property is writable. Unknown native internals are never exposed through reflection. A field not explicitly marked writable is rejected even if the underlying Java object happens to have a public field.

### Object state

Object operations declare object identity, field/property and expected revision. Only provider-exposed writable properties may be modified. Stale revision and invalid field return structured errors.

### Processor control

Stop terminates execution but does not imply clearing memory. Pause suspends according to game-side capability; restart follows actual game semantics. API reports observed status only after game confirms it.

### Structured program patches

`build.patchProgram` applies a bounded list of line edits to a processor program. Patch previews include `previewSource` so clients can inspect the complete resulting program before commit. Payload:

- `processorId`, `expectedProgramRevision`
- `edits[]` entries: `startLine` (0-based), `deleteLineCount`, `insertText`
- optional `commit` (defaults to `false`)

Edits are interpreted against the original source, must be non-overlapping and have unique insertion points, and are applied bottom-up. The patcher preserves the source newline convention and final-newline bit. The resulting source is reassembled with Mindustry's active processor privilege level. Preview never changes processor state; `commit=true` requires an idempotency key and performs optimistic revision checking. Limits: 256 edits, 10,000 lines and the provider's 100,000-character source ceiling.

### Structured program AST

- \`build.getProgramAst\` returns the processor's current source revision and a line-preserving AST projection. Each node has a stable-within-revision \`nodeId\`, original \`lineIndex\`, \`kind\` (\`statement\`, \`comment\`, \`blank\`, or \`invalid\`), native Mindustry statement class, command token, source text and supported scalar argument fields. Invalid native statements are retained as nodes and surfaced as diagnostics; the response never silently drops source lines.
- \`build.patchProgramAst\` accepts \`processorId\`, \`expectedProgramRevision\`, \`astOperations[]\`, and optional \`commit=false\`. Operations target node IDs from one exact \`getProgramAst\` snapshot:
  - \`replace\`: \`{type,nodeId,source}\`
  - \`delete\`: \`{type,nodeId}\`
  - \`insertBefore\` / \`insertAfter\`: \`{type,nodeId,source}\`
  - \`setArgument\`: \`{type,nodeId,argument,value}\`; the argument must be a public, writable scalar field of the native parsed statement.
- Multiple operations are resolved against the original snapshot and applied bottom-up. A node ID from another source revision, duplicate target, unsupported field, multi-line source injection, invalid enum/primitive value or operation-limit overflow is rejected.
- The resulting source is re-parsed by Mindustry's native assembler and validated for the target processor's actual privilege. Preview does not mutate the processor and returns \`previewSource\`, new revision, AST diagnostics and assembler diagnostics. \`commit=true\` additionally requires \`meta.idempotencyKey\` and atomically updates the processor only if the expected source revision still matches. Clients must fetch a new AST after any committed change.
- Limits: 4,096 AST nodes, 128 operations, 8,192 characters per edited line, and the same overall source-size ceiling as \`build.buildBlock\`.

### Build block/program — IMPLEMENTED

Operation ID: `build.buildBlock`; transport: HTTP POST JSON `/api/v1/agent`; payload: `{processorId, code, commit?, expectedProgramRevision?}`; response: `{accepted, committed, processorId, instructionCount, programRevision, previousProgramRevision, diagnostics}`. The exact JSON Schema (including `code` maximum 65,536 characters and conditional requirement of `expectedProgramRevision` when `commit=true`) is published by `core.getCapabilities.operationSchemas`.

**Replacement semantics: FACT from implementation.** `AgentApiV1.buildBlock` validates the supplied complete `code` string and, on commit, calls `processor.updateCode(code)`. This replaces the processor's entire MLOG source program; it is not a bounded block/region update. The existing processor link set is retained by `updateCode`. Preview (`commit=false`, default) does not mutate. Commit requires `expectedProgramRevision`; the provider computes SHA-256 of current `processor.code` and rejects a mismatch with HTTP 409 `STALE_PROGRAM_REVISION` before calling `updateCode`. The commit mutation requires `meta.idempotencyKey` through the operation journal. Revision checking is optimistic; fetch current state/revision immediately before commit.

### Mindustry schematic Base64

Schematic operations use Mindustry's native `.msch` codec, not a Mlogly-specific container:

- `schematics.inspectBase64`: validates and decodes `payload.base64`, returning name, description, dimensions, tile count, block counts and SHA-256. It never writes to the schematic library.
- `schematics.importBase64`: accepts `base64`, optional `name`, and optional `commit` (default `false`). Preview is read-only. `commit=true` persists the native `.msch` file; it is a mutation and requires `meta.idempotencyKey`. Headless servers write atomically into Mindustry's configured schematic directory so the client can load it later.
- `schematics.exportBase64`: accepts either inclusive world-selection coordinates `x`, `y`, `x2`, `y2`, or a plain `libraryFile` filename ending in `.msch`; it returns native Base64 plus metadata and hash. Coordinates, selection dimensions and library path resolution are bounded before scanning or reading.

Provider limits are advertised through `core.getCapabilities`: 950,000 Base64 characters, at most 16 MiB of decompressed data, at most 128×128 imported dimensions / 16,384 tiles, and Mindustry's active `maxSchematicSize` (64 on the pinned 160.5 target) for world exports. Invalid alphabets, magic headers, unsupported format versions, oversized payloads, and malformed native schematics fail before persistence. The native Mindustry `Schematics.readBase64` / `writeBase64` methods remain authoritative for binary decoding and encoding.

### Trace schema

sequence, processorId, taskId, taskInstanceId/threadId, segmentId, programCounter/instructionIndex, tick/timestamp, commandId, eventType and optional memory/variable/object refs. Trace storage is bounded by an explicit user retention policy; dropped spans and backpressure are visible.




### Extension operation status (not implemented)

The following operation IDs/events are **NOT_IMPLEMENTED** in the current provider registry and must not be advertised as available:

- Core: `core.versionChanged` event; operation cancellation/cancel request.
- Processors: `processors.step`, `processors.trace`, `processors.getInstructionCount`.
- Commands: `commands.subscribeCommandChanges`, `commands.unsubscribeCommandChanges`.
- Memory: `memory.bulkRead`, `memory.bulkWrite`, `memory.watchMemory`, `memory.unwatchMemory`.
- Objects: property subscriptions and standalone revision-inspection operations.
- Debug: `debug.setBreakpoint`.
- Build: `build.destroyBlock`, `build.buildProgram`.
- Schematics: selection preview and batch import/export.

These are **DEFERRED** extensions, not MVP implementation blockers unless a client explicitly depends on them. WebSocket state/trace subscribe and unsubscribe are implemented under the `debug.*` IDs listed in the operation table; they are not command-registry or memory watches. `processors.getCapabilities` and `processors.getTopology` are implemented and included in the live registry.

### Runtime limits and authoritative schemas

For every operation, `core.getCapabilities.operationSchemas[operationId]` contains `transport`, `mutationMode`, `sessionRequired`, `gameThread`, `payloadSchema` and `responseSchema`. The catalog is the source of truth for required fields, types, enums, ranges and maximum lengths. Mutating operations require `meta.idempotencyKey`; build commits additionally require `expectedProgramRevision`. Read operations are naturally idempotent. Runtime-wide bounds include a 1 MiB HTTP request body, loopback-only binding, 60 requests/minute rate limiter, Cell capacity 64 and Bank capacity 512. Provider-specific schema limits include setVar name 128, source code 65,536 characters, line patch 128 edits, AST patch 128 operations / 4,096 nodes and trace page 1,000 events. The live schema catalog must be queried for any additional per-operation bounds; this document does not override it.

### Status interpretation

- **IMPLEMENTED** — operation ID exists in the runtime registry and dispatch path.
- **PARTIAL** — operation exists but documented semantics/validation are not complete for all inputs (currently command semantic validation).
- **NOT_IMPLEMENTED** — no operation/event is registered or dispatched.
- **DEFERRED** — not implemented and intentionally outside the current provider slice; no compatibility promise is made.

### Durable sampled trace history

The sampled event ring is persisted to `trace-history.json` in the mod config directory (5,000 events / 4 MiB), with atomic replacement and 250 ms background flushes. Sequence numbers continue across provider restarts; each event carries `providerInstanceId` so clients can identify the runtime generation. Abrupt termination may lose up to roughly one flush interval of recent samples. **Trace is sampled on application/update cadence, not per instruction; it cannot establish exact executed instructions per simulation tick.** Debug sessions and live WebSocket subscriptions expire on restart and must be recreated.

### Operation journal recovery semantics

The durable journal stores up to 1,024 entries / 8 MiB with a five-minute retention window. A mutation reservation is persisted before dispatch. Completed and failed outcomes survive provider restart. An entry recovered in `RUNNING` state is changed to `ABORTED` with `PROVIDER_RESTARTED`; it is not replayed or executed again. Corrupt journal data fails provider startup closed. Duplicate idempotency keys within retention return the stored outcome rather than executing the mutation again. A timeout is ambiguous: query `core.getOperationStatus` using the operation identity/key before retrying.


## Planned namespaces

The following are planned extension slices; they are not advertised as implemented until their operation schemas, dispatch paths, tests and verification facts are committed.

| Stage | Namespace(s) | Scope | Issue |
|---|---|---|---|
| 1 | `world.query`, `config` read, `display` read | Tile/area/link queries, possible configuration values, display capture | #20 |
| 2 | `world.edit`, `config.set`, selections | Basic world edits, configuration writes and virtual selections; preview/commit for multi-block changes | #21 |
| 3 | `world.place` | Geometry placement, conveyor routing, bridges and power connections | #22 |
| 4 | `player`, `resources`, `chat` | Player basics, team resources and chat | #23 |
| 5 | `player.possess`, `unit` | Possession and controlled unit operations | #24 |
| 6 | `snapshot` | Delta snapshots, bounded attention history and display contents | #25 |
| 7 | `servers`, `admin` | Server discovery/lifecycle and administrative operations | #26 |
| 8 | `editor` | Map/editor tools and entity queries | #27 |
| 9 | `ui.activityPanel` | Floating activity overlay and bounded API call log | #28 |

### Display coordinate system

All display APIs use Mindustry logic-display coordinates: `coordinateSystem: "bottom-left-origin, y-up"`. The origin is the lower-left pixel; X increases rightward and Y increases upward. This convention is part of every display read/write and snapshot response and must not be converted to browser or map-editor coordinates.

Planned operations require an explicit `permissionLevel` in their operation schema (`read`, `write`, `privileged`, or `admin`). Multi-block world mutations use a preview/commit/cancel lifecycle. Non-unit blocks are never applied unless `acceptNonUnitBlocks: true` is explicitly supplied at commit.


### World query, configuration and display read — stage 1

- `world.query.tile` accepts `{x,y}` and returns tile type, rotation, team, health and current config descriptor. Out-of-world coordinates return `WORLD_COORDINATE_OUT_OF_BOUNDS`.
- `world.query.blocksInRadius` accepts `{x,y,radius,types?,chunkSize?}`. `world.query.blocksInRect` accepts `{start:{x,y},end:{x,y},types?,chunkSize?}`. `world.query.worldSnapshot` accepts `{start,end,chunkSize}` and includes every tile in the requested rectangle. Area scans are bounded to 100,000 tiles; pages are at most 200 entries.
- `world.query.blocksInRadiusNext` accepts a server-issued cursor. Cursor state expires after 60 seconds; unknown/expired cursors return `CURSOR_EXPIRED`.
- `world.query.links` returns the union of `Building.proximity`, `Building.power.links` and `LogicBuild.links`. Entries expose `linkType:adjacent|power|logic|liquid` and `linkedTo[]`; item conveyors are represented by their physical `proximity` neighbors, power links by packed positions in `building.power.links`, and logic links retain their native validity/name fields. Non-building tiles return an empty list.
- `config.get` returns current config descriptor and block type. `config.listPossible` accepts either `{x,y}` or `{type}` and returns values discovered from the block's config registry. Item and enum config types are enumerated; free-form text is identified by `supportsSetVar`.
- `display.getContent` returns a PNG framebuffer snapshot, draw operation count and text metadata. `display.getPixels` returns base64-encoded RGBA bytes (`format:"rgba"`) or PNG bytes (`format:"png"` / `"base64"`). Headless mode returns `DISPLAY_CAPTURE_UNAVAILABLE`.
- **Display coordinates:** every display response includes `coordinateSystem:"bottom-left-origin, y-up"`. Origin is the lower-left pixel; X increases right and Y increases up. The pixel capture does not apply browser/editor coordinate conversion. Current provider capture does not yet decode text draw commands (`textCaptureComplete:false`, `texts:[]`) and does not expose a flush tick; these fields remain incomplete pending a renderer-level capture hook.
- All stage-1 operations are `permissionLevel:"read"`, HTTP POST JSON, game-thread-bound, and do not mutate the world.


### World edit and selection — stage 2

- `world.edit.place` accepts `blocks:[{x,y,type,rotation?,config?,team?}]`, `mode:"single"|"batch"`, `preview?`. `world.edit.destroy` accepts coordinate entries; `world.edit.modify` accepts type/rotation/config/team changes. `world.edit.setRotation` applies one rotation to listed coordinates. `world.edit.setConfig` and `config.set` configure one building; `config.setBatch` configures a list.
- Multi-block edits and every non-unit block (`block.size > 1`) require `preview:true`. Preview returns `previewId`, `willPlace[]`, `willDestroy[]`, `willModify[]`, `overlaps[]`, `warnings[]`, `nonUnitBlocks[]`; no world mutation occurs in preview.
- `world.edit.commit` requires `confirm:true`. Non-unit blocks are omitted unless `acceptNonUnitBlocks:true`; `world.edit.cancel` releases a pending preview. Preview TTL is 60 seconds.
- Team overrides are denied with `PRIVILEGED_PERMISSION_REQUIRED` unless the target team matches the active player's team. `write` permission is required for world changes; this stage does not expose privileged bypass.
- `world.edit.select` creates a virtual selection (`rect`, `line`, `circle`, `radius`, `type`). `selectionInfo` is paged; `selectionCopy` returns captured block descriptors and bounds. `selectionMirror` and `selectionRotate` return transformed descriptors without changing the world. `selectionSaveToSchematic` exports the selection bounds through the native schematic codec. `selectionClear` clears virtual state. `selectionDelete` returns a preview; apply it with `world.edit.commit`.
- Stage-2 mutation operations use HTTP POST JSON and idempotency keys. Virtual selection queries are `permissionLevel:"read"`; world mutations and preview lifecycle are `permissionLevel:"write"`.
- **Live verification passed:** preview/commit paths for place, destroy, modify and `config.setBatch` were exercised in a separately queried empty area. `config.get` and `world.query.tile` confirmed applied values/state; the temporary blocks were removed and the area was re-queried as empty. No user structures or processor programs were touched.


### High-level placement — stage 3

- `world.place.line`, `world.place.square` and `world.place.circle` generate placement previews only; every request requires `preview:true`, including single-tile placements. `world.place.confirm` commits the reviewed preview; `acceptNonUnitBlocks` defaults to false and must be explicitly true to include non-unit blocks. `world.place.cancel` releases a pending preview.
- `world.place.conveyorAuto` uses bounded BFS over the active world grid, returns ordered `path[]`, reused conveyor `intersections[]`, and a preview. `world.place.conveyorAuto.commit` applies the preview with the same separate non-unit acceptance flag.
- `world.place.setDirection` also requires `preview:true` and uses the world-edit preview/commit lifecycle.
- `world.place.powerConnect` validates an existing `PowerNode`, target power compatibility, same-team ownership, link range and remaining `maxNodes`; preview returns proposed links and `world.place.confirm` commits them. `world.place.connect` delegates `power`, `conveyor` and `liquid` modes to the corresponding planners; `logic` mode remains explicitly `OPERATION_NOT_IMPLEMENTED`.
- `world.place.bridge` previews and commits a pair of aligned `ItemBridge`/`LiquidBridge` endpoints; both endpoints must be empty and within the block native range and requested `maxSpan`. Automatic conveyor bridge routing (`allowBridges:true`) is deferred and returns `BRIDGE_ROUTING_UNAVAILABLE`; crossing-aware routing is not implemented. `world.place.connect` mode `logic` is deferred and returns `OPERATION_NOT_IMPLEMENTED`. All stage-3 operations are `permissionLevel:"write"`. Live commit paths for line, square, circle, conveyorAuto (without bridges), setDirection, powerConnect and bridge passed in a disposable sandbox; the test area was cleaned and re-read as air.


### Players, resources and chat — stage 4

- `player.list` optionally filters by team; `player.get` returns identity, team, position, death state and current unit/controller details. `player.damage` reports current/max HP; source and last-hit attribution are unavailable and returned as null.
- `player.moveTo` supports `to`, `by`, `toPlayer`, and `toBlock`, with optional offset. `player.respawn` requires a dead player and a valid team core (explicit or best available); it invokes the native player spawn call.
- `resources.block` reads item/liquid module contents and capacities. `resources.core` sums item/liquid contents across every core belonging to the team (Mindustry 160.5 `TeamData` exposes the core collection rather than a single aggregate `coreItems` field). `resources.all` returns per-core snapshots grouped by team.
- `chat.send` can broadcast, team-send, or privately message a player; `asAdmin:true` requires an active admin. `chat.sendServer` broadcasts a server message. `chat.messages` reads a bounded 1000-entry in-memory history captured from `PlayerChatEvent` plus Agent API sends; `since` is Unix epoch milliseconds and `limit` is capped at 500. History is process-local and not durable.
- `player.moveTo`, `player.respawn`, `chat.send`, and `chat.sendServer` are `permissionLevel:"write"`; player/resource reads and `chat.messages` are `read`.
- **Live verification passed on Mindustry 160.5:** `player.list`, `player.get`, `resources.block`, `resources.core`, `resources.all`, `chat.messages`, private `chat.send`, and `chat.sendServer` returned successful responses through `scripts/agent-tty.py`. Chat sends were deliberately limited to a private message to the active player and one clearly labeled server broadcast. No player position or world state was mutated.


### Units and possession — stage 5

- `player.possess` supports same-team `target:"unit"` by native `Call.unitControl`; `player.unpossess` uses `Call.unitClear`. Turret/block possession returns `PRIVILEGED_PERMISSION_REQUIRED` until a safe native controller path is implemented.
- `unit.list` supports team and radius filters; `unit.getState` returns type/team/position/health/controller/command/target/flags. `unit.enemyCommands` reports observable command/target state for units outside the selected team.
- `unit.command` supports move/mine/stop/follow. `attack` and `patrol` currently use move-controller positioning/queueing and are not yet equivalent to dedicated attack/patrol AI. `unit.control` requires that the unit is currently possessed; shoot/move/aim/drill/stop are implemented, while launch returns `LAUNCH_UNSUPPORTED`. `unit.controlMultiple` reports per-unit `NOT_IN_CONTROL` failures for units not possessed by a player.
- `player.possess`, `player.unpossess`, `unit.command`, `unit.control`, and `unit.controlMultiple` are `permissionLevel:"write"`; unit state/list/enemy command queries are `read`.
- Live possession/control verification is pending a suitable same-team unit and test world; no live unit control was attempted.


### Snapshot API — stage 6

- `snapshot.create` accepts categories, optional `since` snapshot ID, `maxBlocks` and `maxMessages`. Snapshot IDs are retained in a bounded 100-entry in-memory store. A supplied `since` must identify a retained snapshot; without `since`, bounded process-local histories/current state are returned.
- `messages`/`chat` use bounded chat history; `resources` captures per-core item/liquid totals; `playerChanges` compares player state with the prior snapshot; `blockChanges` records completed placement and destruction from Mindustry `BlockBuildEndEvent` (the prior block type is captured at `BlockBuildBeginEvent` for breaking) and `BlockDestroyEvent`, including player build-queue actions. `maxBlocks` switches oversized block deltas to summary counts.
- `displays` currently includes display metadata and `coordinateSystem:"bottom-left-origin, y-up"`, not framebuffer pixels. Use `display.getContent`/`display.getPixels` for image data.
- `processorNotifications` and `attention` currently return empty arrays: processor print/message hooks and block damage/fire/reactor/player damage event listeners remain OPEN. World block build/destroy events are observed; summary `byPlayer` attribution is unavailable.
- `snapshot.playerChanges` returns the stored player delta; `snapshot.attentionDetail` returns a requested category payload; `snapshot.ack` records the acknowledged snapshot ID. `snapshot.ack` is `permissionLevel:"write"`; other snapshot operations are `read`.
- `tags.register` accepts exactly `blockChanges`, `chat`, and `messages` as event types. These are the canonical event names; `chatMessage` and `blockDestroyed` are unsupported. Tags return matching events in `meta.delta.tags`; `blockChanges` includes completed build/destroy events from the game event bus.
- Chat history and block-change entries each receive a monotonically increasing process-local `sequence`. Snapshots store both sequence boundaries; subsequent chat and block-change deltas/tag events include entries with `sequence > sinceSequence` and `sequence <= throughSequence`. Client `chat.send` records the outgoing message before dispatch and suppresses its matching server echo, so an immediate next snapshot does not race the asynchronous `PlayerChatEvent`.


### Servers and admin — stage 7

- `servers.list` returns cached and default community server groups (`id:"current"`), ; each entry includes address/port and `catalogReady` reports whether the asynchronous community catalog fetch has completed.
- `servers.join`, `servers.leave`, `servers.launch`, `servers.stop`, and `servers.settings` are implemented for client connections and provider-issued leave sessions; password-based joins are explicitly rejected as `SERVER_PASSWORD_UNSUPPORTED` (501). `servers.launch` remains OPEN because the provider is loaded after JVM startup and no safe in-process world-launch lifecycle is exposed.
- `admin.kick` and `admin.ban` use native server administration APIs and require `Vars.netServer`. `admin.runCommand` delegates to the native server command handler. `admin.save` saves the current save slot; do not invoke during live verification without a backup/explicit save window. `admin.config` returns `ADMIN_CONFIG_UNAVAILABLE` (501).
- All admin operations and server lifecycle mutations use `permissionLevel:"admin"`; `servers.list` is `read`.
- Live verification is pending: the running provider has not loaded this build. No kick/ban/save or other admin mutation was executed live.


### Editor API — stage 8

- Every `editor.*` operation checks `Vars.state.rules.editor`; outside singleplayer/editor mode it returns `EDITOR_REQUIRED`.
- `editor.query.entities` scans the requested rectangle and returns spawn-like blocks, units and buildings.
- `editor.map.load/save/new`, `editor.tool.brush/symmetry`, and `editor.history.undo/redo` are registered but return `EDITOR_OPERATION_UNAVAILABLE` while in editor mode. The Mindustry 160.5 editor mutation/history adapter remains OPEN; no map mutation is simulated.
- `editor.query.entities` is `permissionLevel:"read"`; editor mutations are `write`. Live verification is pending access to editor mode.


### API activity panel — stage 9

- `ui.activityPanel.enable/disable/toggle` control a floating draggable client overlay. The panel is collapsible and has a Clear button; `ui.activityPanel.clear` also clears its bounded ring buffer.
- `ui.activityPanel.status` returns enabled/visible, entriesCount and lastEntryTime. `ui.activityPanel.getLog` accepts limit (1..100) and `since` (Unix epoch milliseconds).
- The ring buffer retains the latest 100 API calls. Entries contain op, requestId, epoch-millisecond time, ok/error/replayed status, durationMs, payloadSummary and responseSummary. Summaries are truncated to 512 characters and redact password/token/secret/apiKey fields.
- Enable/disable/toggle/clear are `permissionLevel:"write"`; status/getLog are `read`. The overlay is installed after ClientLoadEvent; headless mode has the log API but no graphical overlay.
- Live overlay verification is pending until the rebuilt JAR is loaded into the graphical 160.5 client.


### Tooling

See [`docs/tooling.md`](../tooling.md) for the compact Python TTY client, one-shot/batch/REPL modes, aliases, measured invocation character savings and verification notes. Entry point: [`scripts/agent-tty.py`](../../scripts/agent-tty.py).



### Known limitations / Deferred

- `world.place.conveyorAuto` with `allowBridges:true`: deferred. It returns `BRIDGE_ROUTING_UNAVAILABLE`; routing through an existing conveyor/block with paired bridge endpoints and non-unit confirmation is not implemented. Tracked in Stage 3 issue #22.
- `world.place.connect` with `mode:"logic"`: deferred. It returns `OPERATION_NOT_IMPLEMENTED`; logic-link target validation and native control/link mutation are not implemented. Tracked in Stage 3 issue #22.
- `player.moveTo`: partial/deferred for live use. The handler accepts `to` and `toBlock` and returns requested coordinates, but follow-up `player.get` did not confirm the player position changed. `by` with negative deltas was rejected by the old shared non-negative point schema; the schema now uses a signed numeric vector for `target`/`offset`. Re-verify after the updated mod is loaded. `toPlayer` remains unverified because the live session had no second player. The handler directly sets position; it does not calculate a path, so unreachable-path/partial-movement semantics are not implemented.
- `player.respawn`: partial/deferred. The live-player guard returns `PLAYER_NOT_DEAD`; successful respawn and explicit `coreBlock` binding remain unverified because no safe supported damage/kill operation is available in this test session.
- `player.damage`: live read-only check passed; repeated calls did not apply damage. `lastDamage` and `sourceType` currently return `null` because attribution is not implemented.
- Stage 5 live discovery: when the player controls a turret, `player.unit()` is a Player-controlled unit. `unit.control` executes its action but response serialization failed because `unitDescriptor` called `Unit.command()`; `isCommandable()` alone is not a sufficient guard for this controller. `unitDescriptor`, `unit.command` and `unit.enemyCommands` now require `unit.controller() instanceof CommandAI`. Live re-verification requires loading the updated mod.


# Agent API: event-driven AI contract

## Response and observation invariants

- Ordinary successful API responses do not embed `meta.delta` or advance snapshot cursors. Full snapshots are explicit and must be requested with `snapshot.create` / `agent-tty snapfull`.
- The AI controller polls `event.feed.poll` and `event.feed.summary`; it does not request full snapshots in its steady-state loop.
- Chat messages are held for a 10 s aggregation window and emitted as one `chatBatch` event (single-message windows are also emitted after the window closes).
- The mod retains ownership metadata for the latest 50 placed block positions; destruction of a known local-team block emits a HIGH `ourBlockDestroyed` event. Older/unknown positions do not receive invented ownership.
- The event feed is bounded to 512 entries, orders HIGH before NORMAL before LOW, and drops lower-priority queued events before rejecting a higher-priority event.
- Deduplication is keyed per threat/event key. First event is immediate; repeated events are suppressed with a 500 ms exponential interval, capped at 32 seconds. A new accepted event resets the suppression count. For scanned threats (enemyNearCore/fire/coreDamage), the dedup gate is cleared when the threat is no longer observed, so a later incident is immediate again.
- The controller checks the event feed at 1 s intervals and at 250 ms after an urgent event. Periodic summary cadence is 15 s.
- Build operations in survival use `build.queue.add`; `world.edit.place` is not a survival write path and returns `SURVIVAL_USE_QUEUE`.
- No controller allowlist entry can send chat, run admin commands, edit processor source, or call direct world mutation operations.

## Block attribution

- `BlockBuildBeginEvent` / `BlockBuildEndEvent` expose the initiating `Unit` and `Team`; those are recorded as `byType=unit` with the event team.
- A player ID is only recorded when the event unit can be matched to a live `Player.unit()` reference. The local-player flag is true only for an exact match to `Vars.player`.
- `BlockDestroyEvent` alone does not expose an actor. It is recorded with `byPlayerId=null`, `byType=unknown`, `isLocalPlayer=false`; the local player is never substituted as author.
- This provider does not claim to attribute remote player-controlled units unless Mindustry exposes a matching live `Player.unit()` reference.
- `teamId` is the event team when available, otherwise `-1`.

## Attention coverage

Collected:
- `blockDestroyed` for critical block-name classes (core/reactor/turret), with `reason=enemyHit` only when a matched event actor (unit/player) belongs to a non-local team; otherwise `reason=unknown`. Mindustry does not expose a causal proof for fire/explosion through this event path.
- `coreDamage` from sampled allied core health decreases.
- `enemyNearCore` from enemy units inside the 30-tile core radius.
- `fire` from fire overlay tiles inside the 30-tile core scan region.

NOT_COLLECTED (Mindustry v160.5 public event/API limitations; no synthetic empty events are emitted):
- `reactorNoCooling`: no stable public event for reactor cooling failure is exposed by this provider; heat/liquid simulation state is not currently instrumented.
- `playerDamage`: no stable player-damage event attribution path is currently wired into the provider.
- Exact destruction cause (`enemyHit` vs `fire` vs `explosion`): `BlockDestroyEvent` has a tile only; causal source is not part of the event payload. The `reason` value is only attributed when an actor team is available; fire/explosion cause is not inferred.
- `processorNotifications`: no stable public hook is exposed for processor `print`/`message` output. Native processor execution is not patched or bytecode-instrumented.

## Named plans

`plan.save` stores a named block list `{x,y,type,rotation,config}` with metadata in `named-plans.json`, outside snapshot state. `plan.list/get/delete/pause/resume/activate` manage the store. `plan.restore` submits saved positions through `build.queue.add` in survival and `world.edit.place` in sandbox. Survival restore requires a live local builder unit. The plan is not a schematic and retains original world coordinates.

## Worker dispatcher

The provider persists up to 8 named workers in `workers.json` and advertises at most 3 runnable per scheduling query. Workers have priority, persistent/temporary flag, RUNNING/PAUSED/STOPPED state and bounded 200-entry reports. The controller gives each runnable worker its own Qwen inference cycle with its assigned task and shared event/state context, then writes its report back into the common context. Worker cycles are sequential and bounded; they are not separate OS processes or independent model instances.

## Chat latency and scheduling (measured 2026-12-23)

- Incoming chat is appended to the durable in-memory pending queue without a cooldown. Fast-path replies are evaluated even while a previous arbitrary chat inference is still running; the former one-second `CHAT_MAX_BATCH_SECONDS` submission throttle was removed. Non-fast-path inference remains single-flight to avoid concurrent Qwen requests and out-of-order replies; messages arriving during it remain queued and are submitted immediately after it completes.
- Synthetic greeting fast-path measurement: 0.43 ms for matching plus controller action dispatch with the Agent API transport stubbed (`chat.send` returned `status=ok`). This is not a live network/API end-to-end measurement.
- Synthetic arbitrary-question Qwen inference: 20,270.66 ms on the configured local model, returned one `chat.send` action. Arbitrary chat taking more than 3 seconds is a known limitation; do not describe it as near-instant. The model/endpoint/timeout settings were not changed.
- A live incoming player message and live outgoing chat delivery were not used for this benchmark. Live API delivery latency remains OPEN until a player sends a message and the controller log records `CHAT_*` timestamps. `CHAT_FASTPATH_REPLY.latency_ms` now measures monotonic time from controller receipt to completed API action; older log entries used the event timestamp (message age), not processing latency. `CHAT_INFERENCE_DONE.latency_ms` measures elapsed time from inference submission through completion.

## Controller

### Chat latency verification (2026-12-23)

- Synthetic incoming `привет` passed through the production `fast_chat_reply` matcher and `execute_actions` with an isolated fake TTY transport: **0.43 ms** matcher-to-dispatch; one `chat.send` action was accepted by the fake transport. This excludes Agent API/network time.
- A separate one-shot real `agent-tty raw chat.send` reached the live Agent API and returned `ok=true` in **960.41 ms**. Only one diagnostic broadcast was sent. At the time of the probe, `player.list` contained only the agent itself; no other player was online.
- A synthetic non-FAQ player question passed through the real local Qwen `infer(..., num_predict=96)` and returned one `chat.send` action in **20,270.66 ms**. No game chat message was sent by this inference benchmark.
- **Known limitation:** arbitrary chat inference exceeds the 3 s target on the current Qwen runtime (measured 20.27 s). Do not describe arbitrary replies as fast; model/runtime latency is the limiting factor.
- `CHAT_MAX_BATCH_SECONDS=1` is a **1 s minimum interval between chat inference submissions**, not a 1 s aggregation hold window. Pending messages are batched up to 30 when submitted. The server-side event-feed chat aggregation is a separate 10 s mechanism.
- New main and worker inference cycles are only scheduled when `pendingChat` is empty and no chat future is active. An inference already running when a chat arrives is not cancelled and may overlap the chat inference; this remains a source of contention.
- No real player-originated incoming chat was available for end-to-end live response measurement. The current connected player list had only the agent.


`scripts/mlogly-ai-controller start|status|stop` runs a local Qwen 4B loop. API traffic is sent only through `agent-tty --batch < /tmp/ops.txt`. Ollama traffic is local at `127.0.0.1:11435`, the Vulkan-enabled Intel Arc A380 instance (`OLLAMA_VULKAN=1`). The controller defaults to `qwen3.5:4b`; override `OLLAMA_HOST` or `MLOGLY_MODEL` only when explicitly configured. The launcher owns a transient user-systemd unit with restart-on-failure so the controller survives the game/mod bootstrap process; the mod starts it on load. The controller allowlist is read-only plus `build.queue.add`, plan lifecycle, and worker lifecycle/report operations. Each build action is capped at 8 blocks per inference cycle. The controller requests snapshots every 3 seconds (messages, processor notifications, block changes, attention, player changes, chat, resources and displays); event feed is polled continuously. Resources, players, workers, plans and build.queue.status are sampled every 15 seconds. Chat is read incrementally and chat.send is limited to direct replies to the agent. The controller auto-joins MeowIsland at 31.76.108.228:6004 when no server session is connected, and checks the connection every 60 seconds. Qwen is pinned on Vulkan with keep_alive=-1 only while the controller runs and is explicitly unloaded on controller stop. The CPU Ollama listener at 127.0.0.1:11434 is disabled. Agent API requests are paced to avoid the local rate limit.


## Immediate chat handoff and gameplay toolkit — 2026-12-23

- Incoming chat is handed to inference one message at a time as soon as the event feed or snapshot delta exposes it; the controller no longer waits for a batch or a previous chat inference to finish. Up to eight chat inferences may be in flight concurrently.
- Chat message bodies are volatile: `recentChat` and `pendingChat` are not written to `ai-memory.json`, and unanswered messages are not replayed after a controller restart. Only an in-memory bounded deduplication set remains while the process runs.
- The in-game gameplay toolkit exposes the existing Agent API operations `unit.list`, `unit.getState`, `unit.command`, `unit.control`, `unit.controlMultiple`, `player.moveTo`, `player.possess`, and `player.unpossess` to Qwen. Unit commands are restricted by the provider to the local player's team; player possession is constrained to same-team controllable targets. Player and unit mutations are rejected when the configured local agent player is absent.
- Chat inference receives a live snapshot of player state, core resources, and allied units before it is submitted, allowing explicit player instructions to be translated into gameplay operations in the same response.
- Automated verification covers volatile chat handling, duplicate suppression, restart non-replay, and the gameplay operation allowlist. Live gameplay commands still require an observed in-game request and are not simulated as successful.
