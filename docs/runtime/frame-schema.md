# PROPOSED: Dynamic task frame schema

**Status: PROPOSED.** This is a serialized runtime data contract, not an implementation.

## 1. Frame envelope

A frame is an owned, versioned structure with named sections. It is not a flat list of unrelated fixed offsets.

```json
{
  "header": {
    "taskId": "task-id",
    "instanceId": "instance-id",
    "segmentId": "segment-id",
    "resumeContinuationId": "continuation-id",
    "schemaVersion": 1,
    "capabilityFlags": ["HAS_CLOCK"],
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
  },
  "extensions": {}
}
```

This JSON is a logical description. Runtime serialization uses numeric shared-memory slots and schema-defined encodings; strings and object pointers are not written as raw native memory.

## 2. Sections and presence

| Section | Required | Content | Versioning |
|---|---|---|---|
| header | yes | taskId, instanceId, segmentId, resumeContinuationId, schemaVersion, capabilityFlags, frameBase | Fixed section with its own sectionVersion |
| locals | yes | live local variables at a safe point; may be empty | Own sectionVersion |
| temps | no | temporaries live across Processor Yield | Own sectionVersion |
| control | no | loopState[], callStack[], exceptionState, awaitingOp | Own sectionVersion |
| clock | no | wait deadlines, poll.next, timerQueueRef | Own sectionVersion |
| extensions | no | namespace-keyed payloads for future features | Each namespace has own sectionVersion |

Presence is determined by constructs present in the continuation and the L4 liveness result. L4 sets header.capabilityFlags for every present/required optional section. In serialized binary form capabilityFlags is a bit mask; the JSON array above is its human-readable notation. Header and locals are mandatory; `locals` is always present, even if it contains zero values. Runtime reads only sections required by capabilityFlags and the section directory.

Each wait node has its own stable slot keyed by waitNodeId. Nested waits do not alias or reuse one another's deadline slots.

## 3. Schema evolution and compatibility

- header.schemaVersion is a monotonically increasing integer.
- A runtime supporting version N accepts compatible frames with schemaVersion less than or equal to N.
- schemaVersion greater than N is rejected with CTX_SCHEMA_TOO_NEW.
- Additive evolution may introduce new optional sections and fields. Newer runtimes continue to read older compatible versions. Unknown optional extension namespaces may be skipped only when they are not required by capabilityFlags or the continuation.
- Removing a field, changing a field's encoding/meaning, or making an optional section mandatory requires a new incompatible schema revision and an explicit migration.
- Every section carries sectionVersion; an unsupported sectionVersion yields CTX_SCHEMA_MISMATCH with section name and expected/actual versions.
- Automatic migration is restricted to additive changes (filling absent optional fields with zero/default). Semantic migrations are rejected unless a registered migration exists.
- A too-new schema is never guessed or partially restored.

## 4. Page-based shared-memory placement

The frame is allocated in logical shared-memory pages, not as one physical Memory Cell record.

- compiler.conf `sharedMemory.pageCells` controls the number of Cell blocks per page. Suggested initial profile: 32 Cell blocks per page. This is a profile value, not a universal constant.
- One Memory Cell block supplies 64 numeric slots; one Memory Bank block supplies 512. Page allocator allocates logical pages across either physical type or a sequence of physical ranges. Cell/bank indexes are never exposed as frameAddress.
- A frame spans one or more pages and begins at a page boundary. `header.frameBase` references the first logical page; every page reference is page-level and opaque.
- header.frameBase and frameRef are opaque logical page references. They are never raw physical link indices or processor-local addresses.
- Per-processor link mapping resolves logical frame pages to the currently attached physical cell/bank blocks.
- Allocation never overlaps another region. If no page range is available, frame.alloc returns FRAME_MEMORY_EXHAUSTED.
- Compaction cannot move a live frame unless an explicit relocation protocol updates every frameRef/owner reference.

## 5. Liveness, Object rules and compression

- Only values live across a safe point are placed in locals/temps, based on backward CFG liveness.
- Native Building/Unit/Object references are not serialized. If a live native Object is required, the task is static under the accepted static/dynamic task model.
- Zeroing: unused/released numeric slots are zeroed before page reuse. Null-like values use a schema-defined validity bit/tag; no native null pointer is stored.
- Optional compression pass: `mly.frame.compress`, configured by `passes/mly.frame.compress.conf.json`. Compression is disabled by default. When enabled, header.capabilityFlags contains COMPRESSED; unsupported runtimes reject with CTX_COMPRESSION_UNSUPPORTED.

## 6. Access contract

These operations specify behavior only; they do not prescribe implementation language or transport:

- `frame.alloc(sizeHint, capabilityFlags) -> frameRef | error`
- `frame.read(frameRef, sectionName) -> sectionData | error`
- `frame.write(frameRef, sectionName, sectionData) -> ok | error`
- `frame.free(frameRef) -> ok | error`
- `frame.validate(frameRef, expectedSchemaVersion) -> ok | error`

Ownership is single-writer: the instance owning a frame is the only writer of its sections. Scheduler may inspect a stable header for dispatch decisions but must not mutate frame sections. Readers validate the header/commit generation before trusting a multi-slot section. A stale owner/generation cannot write into a reallocated frame.

## 7. Required diagnostics

- CTX_SCHEMA_TOO_NEW
- CTX_SCHEMA_MISMATCH
- CTX_COMPRESSION_UNSUPPORTED
- FRAME_MEMORY_EXHAUSTED
- FRAME_OWNER_MISMATCH
- FRAME_STALE_GENERATION
- FRAME_SECTION_MISSING


## 8. Required header/section descriptor details — PROPOSED

The section directory is part of the frame encoding. Each entry contains `name`, `sectionVersion`, `offset`, `length` and flags (`required` / `optional`, codec when compressed). The header section has its own `sectionVersion`; `schemaVersion` versions the whole frame envelope.

Known initial capability flags:
- `HAS_TEMPS`
- `HAS_CONTROL`
- `HAS_CLOCK`
- `HAS_EXTENSIONS`
- `COMPRESSED`

Unknown reserved bits are rejected. An unknown section may be skipped only if it is optional and its containing schema version is supported. A required unknown section or capability causes `CTX_SCHEMA_MISMATCH`; a frame schema newer than the runtime maximum causes `CTX_SCHEMA_TOO_NEW`.

The frame access contract remains:
- `frame.alloc(sizeHint, capabilityFlags) -> frameRef`
- `frame.read(frameRef, sectionName) -> sectionData`
- `frame.write(frameRef, sectionName, sectionData) -> ok | error`
- `frame.free(frameRef) -> ok`
- `frame.validate(frameRef, expectedSchemaVersion) -> ok | error`

The owning instance is the only section writer. Scheduler may inspect the stable header and section directory but does not mutate frame sections. Reassignment of pages always follows owner-generation validation and zeroing.
