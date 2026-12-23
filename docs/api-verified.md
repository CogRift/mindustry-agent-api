# Agent API verified contracts

Файл содержит только стабильные факты контракта API: shape запросов/ответов, обязательные поля, коды ошибок и инварианты. Состояние конкретных запусков, processor IDs, program revisions, координаты, размеры конкретных объектов, timestamps и счётчики тестов сюда не записываются.

`operation | verified contract`

commands.validateCommand | Response exposes `valid`, `instructionCount`, `validationComplete` and `diagnostics`; unresolved native argument references can leave semantic validation incomplete and report `NATIVE_ARGUMENT_REFERENCE_UNRESOLVED`.
build.buildBlock | Preview returns an accepted result without committing; commit requires `meta.idempotencyKey` and `expectedProgramRevision`; source is submitted as compressed LogicBuild config through `Call.tileConfig` (not direct `updateCode`); stale expected revision returns HTTP 409 `STALE_PROGRAM_REVISION`. Remote server acceptance is asynchronous and remains pending until synchronized state confirms it.
debug.getTrace | Requires the session identifier in request metadata (`meta.sessionId`); a missing session returns `SESSION_REQUIRED`; debug sessions expire automatically.
world.query.tile | Request `{x,y}`; response includes `{x,y,type,rotation,team}` and may include nullable `health` and `config`; empty tiles return both as `null`.
world.query.blocksInRadius / world.query.blocksInRadiusNext | Initial request requires `{x,y,radius}` and accepts optional `types` and `chunkSize`; next-page request requires `{cursor}`. Response shape is `{cursor,blocks,total,hasMore}`. Expired or unknown cursors return HTTP 410 `CURSOR_EXPIRED`.
world.query.blocksInRect | Request `{start:{x,y},end:{x,y}}`, optional `types` and `chunkSize`; response shape is `{cursor,blocks,total,hasMore}`. `end` must not precede `start`; oversized rectangles return `QUERY_TOO_LARGE`.
world.query.worldSnapshot | Request `{start:{x,y},end:{x,y},chunkSize}`; response shape is `{cursor,tiles,total,hasMore}`.
world.query.links | Request `{x,y}`; response shape is `{links:[...]}`. Each link exposes target coordinates/type, `linkType` (`adjacent`, `power`, `logic`, or `liquid`), `linkedTo[]`, optional name and validity. Results combine `Building.proximity` (physical adjacency, including item-conveyor neighbors; `adjacent` or `liquid`), `Building.power.links` (`IntSeq` of packed tile positions; indexed with `get(i)`, not foreach; `power`), and `LogicBuild.links` (`logic`). Live verification on Mindustry 160.5 observed committed links immediately after commit, without an extra-tick delay.
player.list / player.get | `player.list` accepts optional `team` and returns `players[]`; `player.get` requires `{id}` and returns identity, team, world position, death state and optional current unit/controller/health fields. Unknown IDs return `PLAYER_NOT_FOUND`.
player.moveTo | Requires `{playerId,mode}`; modes are `to` and `by` with signed numeric `target:{x,y}`, `toPlayer` with `playerTarget`, or `toBlock` with tile `blockTarget:{x,y}`; optional signed numeric `offset:{x,y}`. Returns `{ok,x,y}`.
player.respawn | Requires `{playerId}`; accepts optional `coreBlock:{x,y}`. Requires a dead player; live-player requests return `PLAYER_NOT_DEAD`; missing core returns `CORE_NOT_FOUND`. Success returns `{ok,pos:{x,y}}`.
player.damage | Read-only request `{playerId}`; returns `{hp,maxHp,lastDamage,sourceType}`. Last-damage/source attribution is currently unavailable and returned as `null`.
resources.block | Requires `{x,y}` and accepts `mode` (`items`, `liquids`, `both`); returns item/liquid module contents and both capacities. Missing buildings return `BUILDING_NOT_FOUND`.
resources.core / resources.all | `resources.core` accepts optional `teamId` and sums item/liquid contents across all cores owned by that team. `resources.all` returns per-core snapshots grouped by team.
chat.send / chat.sendServer | Both require `{message}` (maximum 2,048 characters) and return `{ok,messageId}`. `chat.send` supports broadcast, team, or private `playerId` delivery; `asAdmin:true` requires an active admin. `chat.sendServer` broadcasts through the native server message call. Both are write operations and require `meta.idempotencyKey`.
chat.messages | Accepts optional `since` (Unix epoch milliseconds), `limit` (1–500; default 100) and `team`; returns `{messages:[...]}`. History is process-local, bounded to 1,000 entries, and not durable.
snapshot.create | includeFull:true explicitly creates the only full snapshot and returns {snapshotId,since:null,deltas,summaryOnly,includeFull}. Otherwise since is required and must identify a retained snapshot; missing since returns BOOTSTRAP_REQUIRED. Categories default to all supported categories.
snapshot.ack | Requires `{snapshotId}` returned by `snapshot.create`; returns `{ok:true}` and establishes the baseline for the next delta. Unknown IDs return `SNAPSHOT_NOT_FOUND`.
config.get | Request `{x,y}`; response shape is `{current,type}`.
config.listPossible | Accepts either `{x,y}` or `{type}`; response exposes `{values,multi,supportsSetVar,type}`.
display.getContent | Request `{x,y}`; response exposes `{type,width,height,pixelsBase64,texts,drawOpsCount,lastFlushTick,textCaptureComplete,coordinateSystem}`. `coordinateSystem` is `bottom-left-origin, y-up`.
display.getPixels | Request `{x,y,format}`; supported formats are `png`, `base64` and `rgba`. Response shape is `{width,height,data,format,coordinateSystem}`; PNG data is base64-encoded and decodes to RGBA pixels. `coordinateSystem` is `bottom-left-origin, y-up`.
display.getContent / display.getPixels | For the same framebuffer, `pixelsBase64` from `display.getContent` and `data` from `display.getPixels` with `format=png` contain the same PNG bytes.
world.place.line / world.place.square / world.place.circle | Preview is optional for unit-size blocks; without preview, editor mode submits unit-size plans directly, while survival mode routes plans to `build.queue.add`. Any block with `size > 1` requires preview and explicit `acceptNonUnitBlocks:true` at commit. `PREVIEW_REQUIRED` is returned if a non-unit placement is attempted without preview.\nworld.place.conveyorAuto / world.place.bridge / world.place.powerConnect / world.place.connect(power) | Preview is mandatory; conveyorAuto only returns a preview, bridge and power-link changes require a preview followed by explicit `confirm:true`. Non-unit blocks are excluded at commit unless `acceptNonUnitBlocks:true` is supplied.\nworld.edit.place / world.edit.destroy / world.edit.modify / world.edit.commit | Preview requests return `{previewId,willPlace,willDestroy,willModify,overlaps,warnings,nonUnitBlocks,placed,failed}` without changing the world. Commit submits native `BuildPlan` entries through the local builder unit's `plans()` queue; `NetClient.sync()` sends that queue in `Call.clientSnapshot`, and the server applies `placeBlock`/`breakBlock` permission checks. The commit response means submitted/pending, not server-confirmed. Missing confirmation returns `CONFIRMATION_REQUIRED`; unknown or expired previews return HTTP 410 `PREVIEW_EXPIRED`; preview lifetime is 60 seconds.
config.setBatch | Request `{blocks:[{x,y,config}],preview?}`; multi-entry batches require `preview:true` and otherwise return HTTP 409 `PREVIEW_REQUIRED`. Preview uses the world-edit preview response; commit submits each configuration through `Call.tileConfig`; the response is pending until synchronized state confirms it. Commit uses `world.edit.commit` with `confirm:true` and `meta.idempotencyKey`.
world.edit.select / world.edit.selectionInfo / world.edit.selectionCopy | Selection creation returns `{selectionId,count,bounds}`; `selectionInfo` accepts `{selectionId,offset?,limit?}` and returns `{blocks,total}`; `selectionCopy` returns `{blocks,origin,bounds}`.
world.edit.selectionMirror / world.edit.selectionRotate / world.edit.selectionSaveToSchematic / world.edit.selectionClear | Mirror accepts `{selectionId,axis}`; rotate accepts `{selectionId,quarterTurns}`; both return `{blocks}` without changing the world. Schematic export accepts `{selectionId,name,tags?}` and returns `{schematicId,base64}`. Clear accepts `{selectionId}` and returns `{ok}`.

Mindustry 160.5 client/server write-path invariants (bytecode inspection; dedicated live test still OPEN):
- `Call.tileConfig(Player, Building, Object)` and `Call.rotateBlock(Player, Building, boolean)` are client-to-server request paths; server handlers use the authenticated `NetConnection.player` and enforce `Units.canInteract` plus `Administration.allowAction` for configure/rotate.
- `NetClient.sync()` sends the local builder unit's `plans()` through `Call.clientSnapshot`; `NetServer.clientSnapshot()` validates place/break plans with `Administration.allowAction` (`placeBlock` / `breakBlock`). Agent world edits enqueue `BuildPlan` entries instead of mutating `Tile` directly.
- Logic processor source is serialized with `LogicBlock.compress(source, processor.relativeConnections())` and submitted through `Call.tileConfig`.
- `Call.setTile(Tile, Block, Team, int)` and `Call.removeTile(Tile)` are server-to-client notifications (`allow(server=true)` rejects them as incoming server packets); they are not valid client-to-server placement/destruction APIs. `Call.constructFinish` / `deconstructFinish` are not client request APIs either.
- These code-level facts do not prove that a dedicated server accepts a particular operation. Permission-dependent rejection and post-sync confirmation require the dedicated live scenario.
- `NetClient.sync()` also transmits the builder's `updateBuilding` flag. `NetServer.clientSnapshot()` applies it with `Unit.updateBuilding(boolean)` and rebuilds the server-side build queue from submitted plans. The `build.plan.pause/resume/edit/clear` operations update this client-side queue/flag; server state follows the next normal client snapshot.
- `build.plan.get` returns `{unitId,paused,updateBuilding,count,plans}`; `build.plan.pause` / `resume` toggle the builder flag without discarding plans; `build.plan.edit` replaces one queue entry by zero-based `index` with `mode: place|break` and optional position/type/rotation/config; `build.plan.clear` empties the queue and clears the active build. All write responses report `syncState: clientSnapshot`, not server-confirmed completion.
Delta response envelope | Every successful non-snapshot.create response includes meta.delta; error responses omit meta.delta and do not advance the cursor. meta.delta contains {snapshotId,since,events,tags,chat,displays,hasMore,bootstrapRequired}.
Bootstrap | An HTTP request without meta.since returns meta.delta:null, meta.bootstrapRequired:true, and meta.bootstrapHint; no world data is included. Only snapshot.create with includeFull:true initializes a full-world cursor.
Delta filtering | meta.events selects event types (omitted means empty); meta.tags selects registered tags (unknown tags are ignored with meta.warnings); chat always includes new messages since the cursor; displays contains changed metadata only, not pixels.
agent-tty | Stores meta.delta.snapshotId in /tmp/agent-api-session.json and auto-injects it as meta.since on the next API request. --no-auto-since disables this; --since <id> overrides it. All Agent API calls use the PATH command agent-tty.
Live verification | Bootstrap: meta.delta:null, bootstrapRequired:true and bootstrapHint; agent-tty exits 0 and preserves cursor. snapshot.create includeFull:true returns full non-summary snapshot and cursor; subsequent ping returns empty delta with new snapshotId. Canonical tags.register types are exactly blockChanges, chat and messages; chatMessage and blockDestroyed are rejected. chat.send records before RPC dispatch, suppresses matching echo, and uses monotonic chat sequence; live send followed by ping with original since returned the message in meta.delta.chat and meta.delta.tags. BlockBuildBeginEvent captures the original type for breaking; BlockBuildEndEvent records completed place/destroy; BlockDestroyEvent records other destruction. Block events use monotonic sequence boundaries. Live build.queue.add placed conveyor; next ping returned placed event in meta.delta.blockChanges, meta.delta.events and tag. world.edit.destroy removed it; next ping returned destroyed event with original type conveyor in all three views; tile query confirmed air.


# API verification status

## 2026-12-22 implementation status

- Unit tests: constrained `cleanTest test jar` completed successfully after fixing null-valued event payload copying and updating tests for the event-only response contract.
- Agent API live state: `agent-tty ping` returned `NETWORK_ERROR` / connection refused. Mindustry process and Agent API are not active at the time of this check.
- `LIVE_VERIFY_PENDING`: no live world was available. No claim is made for player-vs-player authorship, build queue restore, event priorities under live combat, or worker interaction in a running world.
- `processorNotifications`, `reactorNoCooling`, `playerDamage`, and exact destruction cause are explicitly `NOT_COLLECTED`; see `docs/debug/agent-api.md` for reasons.
- No live Agent API chat-send operation was invoked during this implementation; unit tests use isolated fixtures.

## Required live verification when game/API is running

1. `agent-tty ping` must return `alive=true`.
2. `agent-tty snapfull` is an explicit one-time bootstrap; subsequent ordinary responses must not include `meta.delta`.
3. Poll `event.feed.poll` and verify HIGH priority for core damage, enemy-near-core, fire and critical block destruction; repeat an identical event and verify increasing suppression interval.
4. Submit a harmless builder plan through `build.queue.add`; inspect the resulting block change. Compare local-player and remote-player build/destroy actions. Unknown actors must remain null/unknown, never the local player by default.
5. Exercise `plan.save/list/get/pause/resume/activate/restore/delete` on a sandbox build plan; verify original coordinates are retained.
6. Exercise worker register/limit/pause/resume/stop/report/list and verify reports remain internal (no game chat).
7. Verify no chat output from the controller.

## Live verification — runtime session

- Agent API is reachable on the running Mindustry v8 build 160.5 process; `ping` reports `alive:true`. A single `snapfull` completed the initial bootstrap.
- `world.query.worldSnapshot` and `world.query.tile` returned live tile data with the documented tile shape. `resources.core`, `event.feed.poll`, and `event.feed.summary` returned valid responses; the sampled event feed was empty, so no threat event is claimed as observed.
- `player.list` returned an empty player collection while the world query and core-resource query were available. Local/remote authorship, build/destroy attribution, and survival restore therefore remain `LIVE_VERIFY_PENDING`; no actor is inferred or substituted.
- Named-plan live lifecycle verified: save, list, get, pause, resume, activate, and delete returned successful responses. Stored block coordinates, rotations, and types round-tripped through `get`. Restore remains `LIVE_VERIFY_PENDING` because there is no local player/builder in the current API player collection; no build was submitted for this probe.
- Three persistent workers registered successfully. Pause/resume, stop, and worker report/list paths returned their documented states; a stopped worker rejects resume with `WORKER_STOPPED`. Worker registry and reports survived a controller stop/start cycle and were returned from the persistent `workers.json` store. The scheduler exposes at most three runnable workers; no chat operation is in the controller allowlist.
- Live fire, core damage, enemy-near-core, and critical-block-destruction scenarios were not safely reproducible in this session and remain `LIVE_VERIFY_PENDING`. `processorNotifications`, `reactorNoCooling`, `playerDamage`, and precise destruction cause remain `NOT_COLLECTED`.

## Additional verification — event scheduling and MeowIsland access

- Synthetic event-feed tests verify HIGH/NORMAL/LOW ordering, bounded-queue eviction of LOW for HIGH, summary rate limiting, dedup reset, and exponential suppression intervals of 500 ms, 1 s, 2 s, 4 s, 8 s, 16 s, then a 32 s cap.
- Dispatcher tests verify synthetic event feed consumption does not bypass worker priority ordering or the three-worker parallelism cap; pause/resume changes the runnable set and reports remain in the worker context. These tests do not invoke an LLM or claim an autonomous event-to-task inference cycle.
- During the MeowIsland connection attempt, the live event feed emitted HIGH-priority critical `blockDestroyed` events. Unknown initiators were represented as `byPlayerId:null`, `byType:"unknown"`, `isLocalPlayer:false`; the observed `teamId` was retained and the destruction reason remained `unknown`. This confirms the unknown-actor path without attributing the events to the local player.
- The saved MeowIsland server group was found in the local server catalogue. The first endpoint returned `connecting` and then disconnected. A second endpoint returned world data and briefly exposed one dead player; `player.respawn` returned `CORE_NOT_FOUND` because the loaded world had no core. The connection then disconnected, `player.list` became empty, and world dimensions returned to 0×0. Further endpoint attempts were rejected as `ALREADY_CONNECTED`. No player attribution or world restore was fabricated.
- `plan.restore` was executed against a temporary one-block plan and returned `PLAYER_UNAVAILABLE`; the temporary plan was then deleted. Both supported paths require a live local player: survival calls `build.queue.add` (live builder required), non-survival calls `world.edit.place` (live local player required). Restore remains `LIVE_VERIFY_PENDING` until a live local player is available.
- `editor.map.load` and `servers.launch` are unavailable in this provider (`editorMutationUnavailable` / `SERVER_LIFECYCLE_UNAVAILABLE`); the API cannot independently load the MeowIsland map or start a local sandbox session.

## Controller reliability invariants

- The long-running controller sends Agent API traffic only through agent-tty; multi-operation requests are written to a batch file and passed with --batch-file. It uses --no-auto-since for ordinary calls so the CLI shared session cursor cannot silently override the controller snapshot cursor.
- PROVIDER_RESTARTED, SNAPSHOT_NOT_FOUND, BOOTSTRAP_REQUIRED and MISSING_SINCE trigger an automatic agent-tty snapfull re-bootstrap. Each bootstrap uses a fresh idempotency key, then persists the returned snapshotId to the controller snapshot session.
- NETWORK_ERROR, connection refusal and API timeouts use exponential retry backoff (2, 4, then 8 seconds). After three consecutive failures the controller enters API_UNREACHABLE, stops normal API traffic and probes core.ping every 10 seconds until alive:true, then re-bootstraps.
- PLAYER_UNAVAILABLE is a player-context condition, not an API outage. Player-dependent operations are deferred for 15 seconds and the classification is logged once; player-independent event polling, plan reads and worker reports continue. build.queue.status is queried only when player.list contains MloglyAgent.
- Resource snapshot records and processorNotifications with status=NOT_COLLECTED are retained as state history but are not passed to Qwen as actionable events.
- The controller parses and validates the model actions array, records the raw model response when it is empty, persists the returned memory field, and submits valid reports for runnable workers through worker.report. Chat output remains disabled.
- Live no-player plan-store probe: a temporary one-block named plan was saved, read back with plan.get, deleted, and confirmed absent in plan.list while player.list was empty. This exercised the non-player mutation path without placing anything in the world.

## 2026-12-23 — journal, worker context, and cursor verification

### Durable idempotency journal

- The durable operation journal is an idempotency ledger for mutations, not a request/response log.
- Operations classified as read-only by the published contract (`permissionLevel=read` or mutation mode `none`) do not reserve or persist journal entries. This includes `snapshot.create`, world queries, resource reads, player reads, and processor state reads.
- Mutations persist operation name, operation identity, idempotency key, request fingerprint, lifecycle state, timestamps, and a SHA-256 digest of the completed response. Response bodies are not persisted.
- Replayed completed mutations are not re-executed. The replay response exposes completion metadata and the stored digest rather than a response body that is no longer retained.
- The journal is bounded to 8 MiB and 1,024 entries. Completed entries older than 24 hours may be rotated. Running, failed, and aborted mutation identities are retained; a recovered running mutation is marked aborted rather than replayed.
- Startup migration removes legacy read-only entries, converts legacy completed response bodies to digests when available, and retains failed/pending mutations even when their old short TTL has elapsed.
- `core.getCapabilities.operationJournal` exposes `sizeBytes`, `maxBytes`, `pending`, `completed`, and `rotationPolicy`, plus durability and health state.

### Snapshot and world scanning

- `snapshot.create` is read-only and does not increase durable idempotency journal size.
- Radius scans follow `world.query.blocksInRadiusNext` cursors and accumulate pages, up to 32 pages per scan.
- A scan is logged as complete only when the cursor is exhausted and the accumulated count reaches the server-reported total. Otherwise it is logged as partial.

### Worker inference

- Worker inference receives compact context: bounded core/resource summaries, a small relevant worker-finding slice, and a small set of priority events. Full block arrays and full event feeds are not sent to the model.
- Prompt size is conservatively estimated before dispatch and logged as `INFERENCE_CONTEXT`.
- Ollama HTTP 400 caused by context length is retried once with a smaller context and compact output schema. Invalid JSON has a separate compact retry.
- Model name, inference endpoint, generation parameters, and Qwen settings are not changed by this controller fix.

### Verification record

- Build: `cleanTest test jar` completed successfully; Java unit tests passed.
- Controller tests: all 27 Python tests passed, including a 13-page, 1,257-block cursor scan and an HTTP 400 reduced-context retry.
- Live client: Mindustry 160.5 / mod 0.3.0 reported `alive`; installed JAR SHA-256 matched the build artifact.
- Live journal: healthy and durable, below the 8 MiB cap; journal inspection contained no read-only operations.
- Live read test: ten `snapshot.create` requests produced no `snapshot.create` journal entries and no megabyte-scale growth. A small byte increase came from concurrent mutation/acknowledgement records.
- Live scan: `WORLD_SCAN_COMPLETE`, 13 pages, 1,257/1,257 blocks.
- Live workers: `runtime-auditor` returned to `RUNNING` and emitted a successful report. Seven consecutive main inference cycles completed; one context-length HTTP 400 and one invalid-JSON response were recovered by their compact retries, with no terminal inference errors in that run.
