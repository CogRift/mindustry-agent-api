# PROPOSED: dynamic frame schema and page layout

**Status: PROPOSED.** This is the normative serialization contract for dynamic task frames. It does not define the physical allocator implementation.

## 1. Frame model

A frame is a versioned, serializable structure composed of named sections. It is not a flat list of fields. Section presence is derived from the continuation features actually required at the safe point. Each section has its own `sectionVersion`; the frame as a whole has a monotonic integer `schemaVersion`.

The required sections are:

| Section | Presence | Contents |
|---|---|---|
| `header` | Always | taskId, instanceId, segmentId, resumeContinuationId, schemaVersion, capabilityFlags, frameBase |
| `locals` | Always; may be empty | Live local variables needed after the safe point |
| `temps` | Optional | Temporary values live across Yield |
| `control` | Optional | loopState[], callStack[], exceptionState, awaitingOp |
| `clock` | Optional | wait.deadline, poll.next, timerQueueRef |
| `extensions` | Optional | Namespace-keyed extension sections |

Every section has a named descriptor containing at least `name`, `sectionVersion`, `offset`, `length` and section flags. `offset` is relative to the frame's logical page sequence, not a physical cell address.

### Header and capability flags

`header.capabilityFlags` is a bitset describing section presence and encoding features. The initial proposed flags are:

- `HAS_TEMPS`
- `HAS_CONTROL`
- `HAS_CLOCK`
- `HAS_EXTENSIONS`
- `COMPRESSED`

The mandatory `header` and `locals` sections are implicit and do not need presence bits. Reserved bits must be zero. A runtime that encounters an unknown required capability rejects the frame; an unknown optional extension may be skipped only when its descriptor marks it optional.

L4 computes section presence from continuation analysis and emits the final `capabilityFlags`. Runtime readers use the flags and section directory to avoid parsing absent sections.

## 2. Schema evolution and compatibility

1. `schemaVersion` is a monotonically increasing integer in the frame header.
2. Runtime supporting version N accepts frame versions up to N, subject to the compatibility table and per-section readers. A frame version greater than the runtime maximum fails with `CTX_SCHEMA_TOO_NEW`.
3. New versions may add optional sections or fields. Removing a field, changing its meaning, or changing required-section semantics requires an incompatible schema revision.
4. Each section carries an independent `sectionVersion`, allowing a section to evolve without changing unrelated sections.
5. The scheduler checks frame and section compatibility before dispatch/restore. An incompatible section produces `CTX_SCHEMA_MISMATCH` with the section name, stored version and supported version.
6. Automatic migration is allowed only for additive changes with deterministic defaults (zero/null/default values). Semantic migrations are rejected; runtime must not guess how to reinterpret old state.
7. A newer runtime reads older supported frames. Older runtimes must not attempt to interpret a future schema version.

Unknown optional extension namespaces may be ignored only when the enclosing schema version is supported and the section descriptor explicitly declares them optional. Unknown required sections/capabilities are hard incompatibilities, not silent data loss.

## 3. Page-based shared-memory placement

Frames are allocated in page-based shared memory, not as one flat cell array.

- Page size is configured by `compiler.conf` through `sharedMemory.pageCells`. A suggested initial profile is 32 cell blocks per page; the value is a target configuration, not a universal constant.
- A frame occupies one or more contiguous logical pages. `header.frameBase` is a logical reference to the first page.
- The allocator works over the existing unified shared-memory inventory: a Cell provides 64 numeric slots; a bank provides 512 numeric slots. Pages can be backed by either physical form or a sequence of physical ranges.
- Runtime APIs expose an opaque page-level `frameRef` / `frameAddress`, never require callers to address raw cell/bank offsets.
- Frames are aligned to a page boundary. This makes page relocation, migration and compaction operate on page references rather than rewriting every logical field address.
- Physical page-to-cell/bank mappings remain stable for the lifetime of an allocated frame unless the allocator performs an explicit relocation and updates the authoritative frame reference.

Page allocator metadata and free-space accounting belong to the RTOS shared-memory contract. The exact allocator data structure is implementation detail; page identity, alignment and address opacity are contract requirements.

## 4. Liveness, serialization and object affinity

1. Backward liveness analysis on the CFG determines values live across each safe point.
2. `locals` and `temps` contain only values defined before the safe point and used after it. Dead values are omitted.
3. A native Mindustry Object reference (Building, Unit or other live Object) is never serialized as a pointer or numeric payload. If a continuation needs such a value, the entire task is promoted to static under the existing task model.
4. Every serialized user/library value has an explicit serializer and storage descriptor. An unsupported serializer is a compile-time error before frame allocation.
5. Each syntactic wait site has its own stable frame slot keyed by stableNodeId. Nested wait sites never alias or reuse one another's slots while their continuations can be live. Re-entering the same wait site after its prior activation has completed may reuse that site's own slot.
6. Unused slots/padding in allocated sections are initialized to null/zero before the page is assigned to another instance. Reused pages must not expose values from the previous owner.

## 5. Compression

Compression is optional and disabled by default.

- The optional `mly.frame.compress` pass is configured per project at `/rtos/compiler/passes/mly.frame.compress.conf.json`.
- A compressed frame sets `COMPRESSED` in `capabilityFlags` and declares its codec/version.
- Runtime without the declared codec rejects the frame with `CTX_COMPRESSION_UNSUPPORTED`.
- Compression is applied after section serialization and before physical page write. Liveness and section validation occur on the logical uncompressed representation.
- Compression must be deterministic for identical frame data and codec version.

## 6. Ownership and frame access contract

Proposed abstract operations:

```text
frame.alloc(sizeHint, capabilityFlags) -> frameRef
frame.read(frameRef, sectionName) -> sectionData | error
frame.write(frameRef, sectionName, sectionData) -> ok | error
frame.free(frameRef) -> ok | error
frame.validate(frameRef, expectedSchemaVersion) -> ok | error
```

- The owning task instance is the only writer of its frame sections.
- Scheduler/runtime may read the header and section directory to make dispatch/compatibility decisions; it does not mutate user/control sections.
- Transfer of an instance to another processor is a sequential ownership handoff: the old executor must stop writing before the new executor is allowed to restore/write the frame.
- A version field detects stale or incompatible records; it is not a CAS primitive and does not make concurrent multi-writer writes safe.
- Allocation, validation or write failure is explicit and source/runtime-diagnostic-bearing; partial writes must not be reported as a successful committed frame.

## 7. Required frame properties

- Every dynamic safe point has a valid header and mandatory locals section.
- Every section named by `capabilityFlags` exists exactly once in the section directory.
- Every live-across-yield value has one compatible serializer and is represented in the frame.
- No native Object pointer is present in any serialized section.
- Frame page references are aligned, in-range and resolve to allocated pages.
- A runtime rejects unsupported future schema, section or compression versions.
- Distinct nested wait sites have distinct slots.
- Reallocation/zeroing cannot expose bytes/slots from a previous owner.
