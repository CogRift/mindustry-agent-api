# PROPOSED: cross-stage IR and pipeline invariants

**Status: PROPOSED.** These invariants are intended to be testable without inspecting pass implementation. They define contracts for the L0–L8 pipeline and its artifacts.

## Provenance and diagnostics

1. Every source-originating AST/IR operation carries `origin.blockId` and `origin.span`.
2. Every generated operation carries either a direct origin or a synthetic-origin chain leading to source blocks.
3. Lowering, optimization, partitioning and backend relocation may split or duplicate operations, but cannot erase provenance.
4. Every L8 error/warning that relates to user logic maps to at least one source origin; system-generated errors identify the responsible pass/module.
5. Source map ranges must cover every emitted non-boilerplate instruction; explicitly exempted boilerplate must be declared by the producing pass.

**Property tests:** source block ID coverage survives each stage; mapping remains valid after block duplication, splitting, optimization and relocation.

## Determinism and cache identity

1. Stable IDs are derived from stable source/node identity and pass identity, not from traversal timing or native processor state.
2. Generated `tmp_*`, `lbl_*`, `ctx_*` names are deterministic from `passId`, `stableNodeId` and a stable local ordinal.
3. `@counter` is never a seed for user/task-generated identifiers or serialized continuation state.
4. Cache keys include source hash, project revision, pipeline graph hash, pass registry and pass versions, per-pass configs, IR schema versions, command registry snapshot, game/mod build and processor profile.
5. A changed input/version/config invalidates dependent stage artifacts; unrelated stages may be reused only when declared dependency hashes remain identical.

**Property tests:** repeated builds with identical manifests are byte-identical; changing any declared dependency changes the relevant cache key.

## Type and effect preservation

1. L1 resolves all symbols or reports diagnostics; it never silently defaults unresolved values.
2. Every primitive block operation receives effect metadata from a versioned block-family manifest. V1 uses the closed taxonomy: `pure`, `readOnly`, `idempotentWrite`, `nonIdempotentWrite`, `blocking` and `throws`.
3. Compiler normalizes primitive and composite effects to an `EffectSet` using the versioned `effects.join.table.json`. The state-effect axis is ordered `pure < readOnly < idempotentWrite < nonIdempotentWrite`; `blocking` and `throws` are orthogonal modifiers. Therefore `join(pure, blocking) = blocking`, while `join(readOnly, blocking) = {readOnly, blocking}`.
4. Sequence and branch effects use associative, commutative and idempotent join. Function effects are the transitive join of callee/body effects; recursive call graphs are solved to a fixed point.
5. The meaning of an existing class is immutable within an `effectSchemaVersion`. Adding a class or changing class semantics requires an `effectSchemaVersion` increment; incompatible manifests are rejected.
6. Concrete block IDs, lowering patterns and `safePointAfter` policies come from block-family manifests. Compiler implementation does not hardcode the block catalogue.
7. Effects are preserved through L4; a pass may refine an effect only under a declared proof/rule in its versioned contract.
8. Unknown effects are neither safe for speculative replay nor safe to move across a Yield boundary by default.
9. Every Object-capable assignment path promotes the entire task to static; a dynamic continuation never serializes native Object references.

**Property tests:** join associativity/commutativity/idempotence; `join(pure, blocking)=blocking`; nonIdempotentWrite dominance; recursive function fixed-point stability; adding an Object-producing path promotes static; unknown effect cannot be assigned pure; effect preservation holds across async lowering.

## CFG and continuation

1. Every HIR basic block has one explicit terminator and fully declared successors.
2. No implicit fall-through is allowed at L2 or later.
3. Every Task Instance has its own persistent context and logical `resumeContinuationId`.
4. `resumeContinuationId` is a logical key into the continuation table; it is not an instruction index, address or `@counter`.
5. At every scheduler-visible Yield, the compiler-derived conservative may-write set is persisted. It includes every variable that may have been modified since context load, including conditional and transitive call writes.
6. Restore/read set is derived separately for the selected continuation. Liveness may minimize restore work but does not delete persisted modified values.
7. Safe points may not reorder observable non-idempotent effects.
8. Yield inside try/catch/finally is allowed only at compiler-proven loop-safe points; handler, pending exception and finally state survive suspension.

**Property tests:** every resume key resolves once; conditional/transitive may-writes are saved; restore set satisfies continuation reads; CFG terminators and successor sets agree.

## Wait and simulation-clock contract

1. Mlogly-generated code never emits native `WaitI`.
2. Yield uses ordinary vanilla MLOG control flow: save context, publish the Worker outbox result, then jump to the embedded Worker dispatcher. No mod-provided Processor Yield capability exists in the contract.
3. A plain jump without save/commit/outbox publication and dispatcher inbox validation is not a Yield.
4. A `wait(duration)` deadline is evaluated once on entry: `deadline = @second + duration`, with double arithmetic and `@second < deadline`.
5. Mlogly `@second` is simulation time and pauses with the game. Wait deadlines therefore do not elapse during a game pause.
6. Negative, non-finite or not-provably-finite durations fail with `WAIT_DURATION_NOT_FINITE`; zero completes immediately; L8 warns above `maxPracticalWait`.
7. Every wait/poll loop has Yield on each required polling backedge for both static and dynamic Task Instances.
8. `wait until` uses versioned snapshots. Pure and effectful conditions are allowed; effectful conditions are re-executed on every poll and never cached across polls.
9. Poll period precedence is per-pass configuration → project `compiler.conf` → built-in default; the default is one simulation tick.
10. Long-wait diagnostics cover both per-iteration execution cost and total expected `@ipt` consumption.

**Property tests:** no native WaitI; Yield lowering uses only vanilla MLOG; saved write-set is complete; duration is captured once; simulation pause suspends deadline progression; effectful conditions execute each poll; versioned snapshots are internally consistent; nested wait slots remain distinct.

## Effects, safe points and splitting preconditions

1. Safe points are selected from block-manifest `safePointAfter` policies only at CFG boundaries proven safe for effect ordering, context save and exception-region policy.
2. Every potentially unbounded loop and polling loop has a safe point on each relevant backedge or fails with `UNBOUNDED_LOOP_WITHOUT_SAFEPOINT`.
3. Every safe point has a compiler-derived may-write set, continuation, required control-state save and Worker dispatcher transition.
4. Yield inside exception regions is limited to loop-safe points; finally/cancellation behavior is preserved.
5. Splitter cost includes generated dispatcher, context save/restore, mailbox and assignment overhead for both execution classes.
6. Static Tasks are not split or demoted to dynamic due to capacity shortage. Dynamic segments of one Task Instance are strictly sequential.

**Property tests:** safe-point proofs preserve effect order; modified writes survive context switches; no dynamic segment exceeds actual target program-size limits; static tasks either fit their allowed Worker topology or fail explicitly.



## Pipeline graph and pass registry

1. Each node references a registered passId and a valid config schema.
2. Graph order is acyclic; explicit `order[]` is a valid topological order.
3. Every required input port has one producer unless the schema explicitly allows optional input or a merge/fan-in.
4. Every output port has at most one consumer unless the producer contract explicitly permits fan-out.
5. All mandatory stages Frontend, Semantic, Backend and Verify are enabled and reachable.
6. Edges connect compatible artifact kinds and versions; L-stage order cannot regress.
7. Disabled mandatory nodes, unknown pass IDs, incompatible schemas and cycles are hard validation failures.

**Property tests:** randomized DAG validation catches cycles, broken ports, version mismatches, missing mandatory stages and order contradictions.

## Runtime manifest and verification

1. `build/execution-threads.json` describes Tasks, requested/allocated Workers, Task Instances, segment chains and rejected/unplaced allocations.
2. `threadCount` counts requested Worker resources; Task Instance count is determined by start/spawn; segment count is determined by compiler splitting.
3. Every assignment binds one Task Instance to one Worker/Worker group with current Master lease/epoch and dispatch sequence.
4. One Worker runs at most one Task Instance context at a time; a Task Instance is active on at most one Worker at a time.
5. Scheduler/assignment ownership belongs only to Master Kernel. Workers own their result/telemetry outboxes and the instance context only while assigned.
6. A Worker may serve multiple Task Instances sequentially through context save/restore. Workers do not claim/steal work.
7. Every Task Instance context has schema and continuation references; frameRef never embeds a physical link index.

**Property tests:** manifest cross-references resolve; no segment is orphaned; instance count is never inferred from threadCount; no duplicate instance assignment exists; one Worker can switch contexts without state aliasing; stale dispatch identity is rejected.



## Frame schema and page memory

1. Frame `header` and `locals` sections are mandatory; locals may be empty only when the Task Instance has no serializable variables.
2. Persistent context retains the current value of every Task Instance variable, including variables not read by the immediate continuation.
3. At Yield, the compiler-derived may-write set is written back. It includes every variable that may have been changed since the preceding context load, including conditional and transitive call writes.
4. Restore/read set is computed separately and may use liveness; liveness must not shrink the persistent context or the may-write save set.
5. Native Mindustry Object references are never serialized as raw pointers; Object-bearing Task Instances retain processor affinity and require an explicitly validated processor-local storage model.
6. Every section has a `sectionVersion`; the shared `schemaVersion` increments for incompatible context or continuation-table changes.
7. `frameBase` is a logical page reference; pages are aligned and are not exposed as raw cell/bank indexes.
8. Context writes are serialized: only the Worker currently assigned to the Task Instance may mutate it. Master reads metadata but does not mutate user variable sections.
9. Recycled slots/pages are zero/null initialized before reassignment.

**Property tests:** conditional may-writes are persisted; restore sets satisfy resume reads; stale context/schema is rejected; page bounds and ownership are valid; no native Object pointer occurs in shared memory; state is not lost when switching one Worker between instances.



## Declarative effect manifests and join

1. Each block family supplies a versioned manifest carrying `blockManifestVersion` and `effectSchemaVersion`.
2. Primitive block effects are declared by manifests; compiler passes do not hardcode concrete block IDs or lowering/effect mappings.
3. Composite operations carry normalized `effectClasses[]`, computed by `join(A,B)=normalize(A ∪ B)` from the versioned effects.join.table.
4. `nonIdempotentWrite` dominates `idempotentWrite` for replay classification; `blocking` and `throws` remain orthogonal.
5. `safePointAfter` is one of `always`, `afterCommit`, `never`, `conditional`; the Yield Inserter still proves CFG/liveness/effect/exception safety.
6. Unknown or incompatible effect schema is never treated as pure/replay-safe.

**Property tests:** join associativity/commutativity/idempotence, stable normalization, replay classification, manifest version rejection and safe-point placement across sequence/branch/loop/recursive-call/try constructs.

## Agent API v1 wire invariants

1. Every request/response/event carries a compatible `apiVersion`.
2. Every request has a unique `requestId` and namespace-qualified `op`.
3. Optional operations are used only after `core.getCapabilities`.
4. Every mutating request has an `idempotencyKey`; duplicate keys do not execute the mutation twice within the advertised TTL.
5. Event sequence gaps are explicit and recoverable; backpressure is visible.
6. Timeout of a write is an ambiguous result and must be resolved through operation status before retry.
7. Unknown operations/API major versions fail before partial execution.

**Property tests:** unsupported major/op rejection, capability filtering, idempotency duplicate suppression, event-sequence gap handling, timeout ambiguity and backpressure retry hints.
