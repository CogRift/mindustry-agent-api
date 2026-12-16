# ADR-0013: Sectioned dynamic frame schema and page allocator

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Dynamic task context must evolve as compiler features add temporary values, control-flow state, asynchronous waits and library extensions. A flat fixed field list makes optional state expensive and schema migration brittle.

## Proposed decision

- A dynamic frame is a versioned named-section structure.
- Header and locals are mandatory; temps, control, clock and namespace-keyed extensions are optional.
- Header carries schemaVersion, capabilityFlags and logical page-level frameBase.
- Every section has its own sectionVersion.
- L4 computes section presence and capability flags from continuation requirements.
- Frame memory is page-based with configurable pageCells; physical cell/bank layouts are abstracted behind frameRef.
- Liveness serializes only live-across-yield values. Native Objects promote a task to static and are never written to a dynamic frame.
- Nested wait sites have distinct dedicated slots.
- Optional compression is opt-in and codec/version declared. Recycled frame slots are zeroed.
- Owning task instance is the only writer; scheduler may inspect header but not mutate sections.

## Schema evolution

A runtime accepts frame versions up to its supported maximum and rejects newer versions with CTX_SCHEMA_TOO_NEW. Additive migrations may initialize new fields with deterministic defaults; semantic changes require an incompatible schema. Unknown optional extension sections may be skipped only when explicitly marked optional.

## Trade-offs

- Cost: section directories, schema compatibility logic and page allocator metadata add overhead.
- Benefit: optional capabilities remain independently evolvable and readers avoid parsing absent sections.
- Cost: page allocation may fragment memory and requires compaction/relocation rules.
- Benefit: frames can span cell/bank backing ranges behind a stable logical address.
- Cost: compression adds CPU and codec compatibility requirements.
- Benefit: large dynamic contexts may use shared memory more efficiently.

## Acceptance gate

Require schema round-trip/property tests, migration tests across supported versions, page allocator alignment/range tests, zeroing tests, compression negotiation tests and single-writer enforcement before ACCEPTED.
