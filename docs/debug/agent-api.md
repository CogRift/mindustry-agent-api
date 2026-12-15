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

## Envelope

Request: apiVersion, requestId, sessionId, operation, target identity, typed payload and optional idempotencyKey.

Response: requestId, accepted/completed state, typed result or structured error, operation timestamp, provider/game/mod identity and schema revision.

Mutation timeout is ambiguous, not failure. Client queries operation status using the same operation identity instead of blindly resending a write.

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
