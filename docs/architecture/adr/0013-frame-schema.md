# ADR-0013: Sectioned Task Instance context frame schema and page allocator

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Task Instance context must evolve as compiler features add persistent variables, temporary values, control-flow state, asynchronous waits and library extensions. The same persistent context contract supports static and dynamic execution; execution class controls splitting and mobility, not whether modified variables are saved at Yield. A flat fixed field list makes optional state expensive and schema migration brittle.

## Proposed decision

- Every Task Instance has a versioned named-section context frame.
- Header and locals are mandatory; temps, control, clock and namespace-keyed extensions are optional.
- Header carries schemaVersion, capabilityFlags and logical page-level frameBase.
- Every section has its own sectionVersion.
- L4 computes section presence and capability flags from Task Instance context requirements.
- Frame memory is page-based with configurable pageCells; physical cell/bank layouts are abstracted behind frameRef.
- At Yield, a compiler-derived conservative may-write set persists every variable that may have been modified since the context was loaded, including conditional and transitive call writes. Restore/read set is computed separately and may use liveness.
- Native Objects promote a Task to static and are never written to a shared frame as pointers. Object-bearing instances remain processor-affine.
- Nested wait sites have distinct dedicated slots.
- Optional compression is opt-in and codec/version declared. Recycled frame slots are zeroed.
- The currently assigned Worker is the sole context writer until Yield/handoff; Master/Scheduler may inspect header but does not mutate user variable sections.

## Schema evolution

A runtime accepts frame versions up to its supported maximum and rejects newer versions with CTX_SCHEMA_TOO_NEW. Additive migrations may initialize new fields with deterministic defaults; semantic changes require an incompatible schema. A change to continuation-table mapping/semantics increments the shared schemaVersion; old contexts without a compatible migration are rejected with CTX_SCHEMA_MISMATCH. Unknown optional extension sections may be skipped only when explicitly marked optional.

## Trade-offs

- Cost: section directories, schema compatibility logic and page allocator metadata add overhead.
- Benefit: optional capabilities remain independently evolvable and readers avoid parsing absent sections.
- Cost: conservative modified-variable save sets may write values not changed on a particular runtime branch.
- Benefit: context switching does not depend on runtime dirty-variable scanning and cannot silently lose a conditional assignment.
- Cost: page allocation may fragment memory and requires compaction/relocation rules.
- Benefit: frames can span cell/bank backing ranges behind a stable logical address.
- Cost: compression adds CPU and codec compatibility requirements.
- Benefit: large Task Instance contexts may use shared memory more efficiently.

## Acceptance gate

Require schema round-trip/property tests, conditional/transitive write-set tests, independent restore/read-set tests, migration tests across supported versions, page allocator alignment/range tests, zeroing tests, compression negotiation tests and single-writer owner/generation enforcement before ACCEPTED.
