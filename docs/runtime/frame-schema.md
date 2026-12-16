# PROPOSED: Dynamic Task Instance continuation frame schema

**Status: PROPOSED.** This frame schema applies only to dynamic Task Instances, whose contexts must survive Worker multiplexing or permitted migration. Static Task Instances do not use a serialized continuation frame at Yield: their execution context remains processor-resident and each static Worker is dedicated to one instance. Static fixed-size arrays use a separate Task-owned data-memory allocation described in [shared-memory.md](shared-memory.md). The schema below does not define that static array ABI.

## 1. Frame model and envelope

A frame is a versioned serializable structure composed of named sections. It is not a flat list of unrelated fixed offsets. Each section is independently versioned by `sectionVersion`; the whole frame is versioned by a monotonically increasing integer `schemaVersion`.

Logical JSON example:

```json
{
  "header": {
    "sectionVersion": 1,
    "taskId": "task-id",
    "instanceId": "instance-id",
    "segmentId": "segment-id",
    "resumeContinuationId": "continuation-id",
    "schemaVersion": 1,
    "capabilityFlags": 4,
    "frameBase": "logical-page-ref"
  },
  "sections": {
    "locals": {
      "sectionVersion": 1,
      "values": []
    },
    "clock": {
      "sectionVersion": 1,
      "waitDeadlines": [
        {"waitNodeId": "stable-wait-node-id", "deadline": 123.5}
      ],
      "pollNext": null,
      "timerQueueRef": null
    }
  }
}
```

This JSON is a logical description. Runtime serialization uses numeric shared-memory slots and schema-defined encodings; strings, host objects and native object pointers are not written as raw memory. `capabilityFlags` is an integer bitmask in the wire/schema representation, not an array of names. The sample value `4` sets `HAS_CLOCK`.

## 2. Sections and presence

| Section | Required | Contents | Version |
|---|---|---|---|
| `header` | Yes | taskId, instanceId, segmentId, resumeContinuationId, schemaVersion, capabilityFlags, frameBase | Own sectionVersion |
| `locals` | Yes; may be empty if no serializable variables exist | Dynamic Task Instance's persistent serializable local variables and their validity state | Own sectionVersion |
| `temps` | No | Temporary values live across Yield | Own sectionVersion |
| `control` | No | loopState[], callStack[], exceptionState, awaitingOp | Own sectionVersion |
| `clock` | No | wait.deadline slots, poll.next, timerQueueRef | Own sectionVersion |
| `extensions` | No | Namespace-keyed extension payloads | Own sectionVersion per namespace |

Section presence is determined by dynamic Task Instance state requirements and L4's context layout. L4 derives which optional sections are required and sets the corresponding bits in `header.capabilityFlags`. The context retains its persistent serializable variables; at Yield, the compiler-derived may-write set is written back. The section directory and bitmask must agree exactly.

The mandatory `header` and `locals` sections are implicit and do not require `HAS_HEADER` or `HAS_LOCALS` flags. V1 optional bit assignments:

| Bit | Mask | Flag | Meaning |
|---:|---:|---|---|
| 0 | 1 | HAS_TEMPS | `temps` section is present |
| 1 | 2 | HAS_CONTROL | `control` section is present |
| 2 | 4 | HAS_CLOCK | `clock` section is present |
| 3 | 8 | HAS_EXTENSIONS | one or more extension namespaces are present |
| 4 | 16 | COMPRESSED | frame payload uses the declared compression codec |

All other bits are reserved and must be zero in schema v1. A newer schema may define additional bits only through a schema-versioned compatibility change. Reserved unknown bits are rejected. The section directory is authoritative for offsets and lengths; the capability flags declare which optional sections/encodings are present. A flag without a corresponding section, or a required section absent from the directory, is `CTX_SCHEMA_MISMATCH`.

Every wait node has its own stable slot keyed by `waitNodeId`. Nested waits never alias or reuse one another's deadline slots. The same wait site may reuse its own slot after that site's previous activation is complete.

## 3. Schema evolution and compatibility

1. `header.schemaVersion` is a monotonically increasing integer for the whole frame format.
2. A runtime supporting version N may read older versions only when the compatibility registry declares a compatible reader/migration. It rejects a version greater than N with `CTX_SCHEMA_TOO_NEW`.
3. New versions may add optional fields or sections. Removing a field, changing its encoding/meaning, or making an optional section mandatory requires an incompatible schema revision.
4. Every section carries its own `sectionVersion`; unsupported known section versions fail with `CTX_SCHEMA_MISMATCH` and identify the section plus expected/actual versions.
5. Unknown optional extension sections may be skipped only when the enclosing schema version is supported and the directory marks the section optional and not required by capabilityFlags or the continuation.
6. Unknown required sections/capabilities are hard incompatibilities. Runtime must not silently discard state required to resume a continuation.
7. Automatic migration is limited to additive changes with deterministic defaults (zero/null/validity-tag defaults). Semantic migrations require an explicitly registered migration; otherwise restore fails.
8. Newer runtimes may read older compatible frames. Older runtimes must never attempt to interpret a future schema version.

## 4. Page-based shared-memory placement

Frames are allocated in fixed-size logical pages over the unified shared-memory inventory, not as one flat array of physical Cell/Bank indexes.

- Configuration: `compiler.conf.sharedMemory.pageCells` is the number of Cell-capacity units in one logical page. One Cell-capacity unit equals 64 numeric slots, matching one Memory Cell block. A suggested initial profile is 32 units per page (2048 numeric slots); this is a profile value, not a universal limit.
- One Memory Bank block supplies 512 numeric slots, equivalent to eight Cell-capacity units. The allocator may back a logical page from Cell blocks, Bank ranges or a sequence of physical ranges.
- A frame occupies one or more contiguous logical pages and begins at a page boundary. Page allocation never overlaps another live region.
- `header.frameBase`, `frameRef` and `frameAddress` are opaque logical page references. They are never raw physical link indexes, processor-local addresses or Cell/Bank indexes.
- Per-processor logical-to-physical link mapping resolves pages to currently attached Memory Cell/Bank blocks.
- Compaction cannot move a live frame silently. Relocation requires an explicit protocol that quiesces the owner and publishes the new authoritative frameRef/generation before the previous pages are released.
- If the allocator cannot provide the requested pages, `frame.alloc` returns `FRAME_MEMORY_EXHAUSTED`; it must not overlap another allocation or silently shrink a frame.

Page allocator metadata/free-space accounting is separate from task frame sections. Its mutation is serialized by the designated RTOS memory owner. The page size is configured once per project target profile and recorded in the build manifest.

## 5. Context persistence, compiler write sets and Object affinity

1. This frame exists only for a dynamic Task Instance. Its context belongs to the instance, not to the Worker that currently executes it. A dynamic Task Instance has one Worker owner while RUNNING; that Worker is the only context writer until Yield/handoff.
2. L4 computes a conservative **may-write set** for every safe point. It includes each variable that may have been modified since the most recent load of this Task Instance context, using CFG paths, assignments and transitive call/library effect summaries.
3. At Yield, every variable in that may-write set is written back to the persistent context, including conditionally written variables. A value may be written even when its conditional branch did not execute; runtime dirty-variable scanning is not required.
4. The compiler computes a separate **restore/read set** for each continuation. It may use liveness to load only values required for resumption. Liveness must not omit previously modified values from persistent context or shrink the may-write set.
5. `locals` describes the Task Instance's persistent serializable variables, not merely the locals live immediately after the current Yield. Uninitialized values use schema-defined validity/tag state.
6. Native Mindustry Object references (Building, Unit or other live Object values) are never serialized as raw pointers or numeric payloads. Object-bearing Tasks are static and therefore do not use this dynamic frame; their Object state remains in the dedicated processor-resident execution state of their exclusive Worker.
7. Every serialized user/library value has an explicit serializer and storage descriptor. Missing/unsupported serializers are compile-time errors before frame allocation.
9. Every wait node has its own stable slot keyed by `waitNodeId`; nested wait slots do not alias.
10. Released or unused numeric slots are zeroed before page reassignment. Null-like values use schema-defined validity/tag fields; native null pointers are never stored.

The dynamic frame's continuation table uses the shared `schemaVersion`. Any continuation-table mapping/semantics change increments `schemaVersion`; old dynamic contexts without a compatible migration are rejected with `CTX_SCHEMA_MISMATCH`.

## 6. Optional compression

Compression is optional and disabled by default.

- Pass: `mly.frame.compress`.
- Project config: `/rtos/compiler/passes/mly.frame.compress.conf.json`.
- When enabled, header capability flags contain `COMPRESSED` and the frame directory declares codec ID/version.
- Runtime without the declared codec rejects the frame with `CTX_COMPRESSION_UNSUPPORTED`.
- Compression is deterministic for identical frame data and codec version.
- Write-set and context schema validation are applied before compression; restore/read-set selection is applied after frame validation. Compression is an encoding step after section serialization and before page write.

## 7. Ownership and frame access contract

Proposed abstract operations:

```text
frame.alloc(sizeHint, capabilityFlags) -> frameRef | error
frame.read(frameRef, sectionName) -> sectionData | error
frame.write(frameRef, sectionName, sectionData) -> ok | error
frame.free(frameRef) -> ok | error
frame.validate(frameRef, expectedSchemaVersion) -> ok | error
```

- The dynamic Task Instance owns its context logically; the currently assigned Worker is the only physical writer while it is RUNNING.
- Master/Scheduler may read stable header and section directory for compatibility/dispatch decisions; it does not mutate user variable sections.
- Worker handoff is sequential: the former Worker must finish save + outbox publication before another Worker may restore/write the context. A static Task Instance never uses this frame handoff.
- Owner/generation checks reject stale writes into a freed or reallocated frame. A version is not a CAS primitive and does not make concurrent multi-writer writes safe.
- Allocation, validation or section-write failures are explicit; partial writes must not be reported as a successfully committed frame.

## 8. Required diagnostics and properties

Diagnostics include: `CTX_SCHEMA_TOO_NEW`, `CTX_SCHEMA_MISMATCH`, `CTX_COMPRESSION_UNSUPPORTED`, `FRAME_MEMORY_EXHAUSTED`, `FRAME_OWNER_MISMATCH`, `FRAME_STALE_GENERATION`, `FRAME_SECTION_MISSING`.

Required property tests:
- Dynamic frame header and locals always exist; locals may be empty.
- Capability flags agree with the section directory exactly.
- Every compiler-derived dynamic may-write value has one compatible serializer and is persisted at Yield; no native Object pointer occurs.
- Page refs are aligned, in-range and resolve to allocated pages.
- A too-new frame/section/codec is rejected before restore.
- Additive migration is deterministic; semantic migration is never guessed.
- Nested wait sites have distinct stable slots.
- Recycled pages are zeroed before ownership changes.
- A non-assigned Worker/stale generation cannot write the Task Instance context; one Worker can switch between independent contexts without state aliasing.
