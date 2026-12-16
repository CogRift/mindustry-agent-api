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
3. Every dynamic safe point has a continuation table entry and a frame schema.
4. `resumeContinuationId` is a logical key into the continuation table; it is not an instruction index, address or `@counter`.
5. All live-across-yield values are included in the frame and serializable; dead values are omitted.
6. Restore is accepted only when frame schema and continuation table versions are compatible.
7. Safe points may not reorder observable non-idempotent effects.
8. Yield inside try is rejected unless the pass config explicitly enables the documented alternate semantics.

**Property tests:** every resume key resolves once; frame contains exactly the required live values; CFG terminators and successor sets agree.


## Wait and wall-clock contract

1. Mlogly-generated code never emits native `WaitI` for any purpose. Processor Yield is a separate typed operation lowered only through the target capability `processor.yield`, provided by the Mlogly target/mod; a target without it is rejected with `PROCESSOR_YIELD_UNSUPPORTED`. It is never lowered to native `WaitI` or `wait 0`.
2. A `wait(duration)` deadline is evaluated once on entry: `deadline = @second + duration`, with double arithmetic/comparison and `@second < deadline`.
3. L1 rejects negative, non-finite or not-provably-finite duration with `WAIT_DURATION_NOT_FINITE`; zero is immediate completion. L8 warns `WAIT_EXCEEDS_PRACTICAL_HORIZON` when duration exceeds `maxPracticalWait`.
4. Mlogly `@second` is a monotonic double wall-clock in fractional seconds and continues while the game is paused. Stock vanilla Mindustry does not currently satisfy this; compatible targets must provide the wall-clock override capability.
5. Language accuracy target is ±1 processor tick (≈16.7 ms at 60 ticks/s). Runtime checks occur on the first processor slice at/after the deadline; if execution was suspended during pause, the expired wait completes on the first slice after resume.
6. All wait/poll intervals are fractional seconds; `waitUntilPollTicks` is forbidden and `waitUntilPollSeconds` is used.
7. Every syntactic wait site has a distinct stable deadline/frame slot. Nested wait sites never alias or reuse one another's slots.
8. Every polling-loop backedge has Processor Yield. Static wait resumes with resident executor/@counter and consumes one bounded execution slice per check; dynamic wait additionally enters scheduler WAITING_TIMER/WAITING_CONDITION.
9. Program-image size and per-tick runtime throughput are separate budgets.

**Property tests:** no native WaitI reaches any Mlogly-generated module; Processor Yield is emitted only through its separate declared `processor.yield` target capability; duration mutation after entry does not change deadline; negative/NaN/Infinity are rejected; the clock continues through game pause on compatible target; wait completes within the configured ±1 tick bound under the supported profile; nested waits have distinct slots; static polling yields each slice.

## Effects, safe points and splitting preconditions

1. Safe points are selected from block-manifest `safePointAfter` policies only at CFG boundaries proven safe for liveness, effect ordering, serializer availability and exception-region policy. `always`, `afterCommit`, `never` and `conditional` have the exact semantics declared in the manifest contract.
2. Every potentially unbounded loop has a safe point/Processor Yield on each relevant backedge or fails with `UNBOUNDED_LOOP_WITHOUT_SAFEPOINT`. A plain jump instruction does not itself yield.
3. Every wait has an explicit timer/condition continuation transition; every cyclic polling backedge has a distinct Processor Yield operation.
4. Spawn/join/cancel transitions publish and consume state through the versioned runtime contract.
5. Splitter is not specified as implementation-ready until cost units distinguish code size, per-tick throughput, RTOS dispatch and save/restore.
6. Static tasks are never split or demoted to dynamic due to capacity shortage.

**Property tests:** generated boundaries obey safe-point proof; no dynamic segment exceeds target program-size allowance after actual codegen; static tasks are either fully placeable or fail with a capacity diagnostic.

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

1. `build/execution-threads.json` describes all planned execution instances and segments, including rejected/unplaced items with diagnostics.
2. `threadCount` counts task instances; segment count counts sequential parts of one instance.
3. Each dynamic instance references its frame schema and continuation table; each static instance references its resident processor slot.
4. Scheduler and worker modules refer to matching manifest IDs and dispatch identities.
5. All runtime records have explicit schema versions and stale-message identity fields.
6. Frame pages are aligned and allocated from the logical page allocator; frameRef never embeds a physical link index.
7. One instance owns writes to its frame; scheduler may inspect the stable header but cannot mutate frame sections.

**Property tests:** manifest cross-references resolve against generated modules and VerifiedBundle; no segment is orphaned from its instance; no instance count is inferred from segment count.

## Frame schema and page memory

1. Frame `header` and `locals` sections are mandatory; `locals` may be empty.
2. Optional `temps`, `control`, `clock` and `extensions` are present only when required by the continuation.
3. Every section has a `sectionVersion`; global `schemaVersion` is monotonic. Runtime rejects a future unsupported frame version with `CTX_SCHEMA_TOO_NEW`.
4. L4 derives `capabilityFlags` from present sections; flags and section directory must agree exactly.
5. `frameBase` is a logical page reference; pages are aligned and are not exposed as raw cell/bank indexes.
6. Additive migration may fill deterministic defaults; semantic changes require an incompatible schema and are never guessed.
7. Compression is opt-in and indicated by `COMPRESSED`; unsupported codecs fail explicitly.
8. Only the owning task instance writes its frame; scheduler reads header/directory but does not mutate sections.
9. Recycled slots/pages are zero/null initialized before reassignment.

**Property tests:** mandatory-section presence, section/flag agreement, compatible schema upgrade, future-schema rejection, page alignment/range checks, compression capability rejection, single-writer identity and no stale data after page reuse.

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
