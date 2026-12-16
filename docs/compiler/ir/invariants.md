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
2. Every operation has a known effectClass or a conservative explicit unknown-effect diagnostic.
3. Effects are preserved through L4; a pass may refine an effect only with a proof/rule recorded in its contract.
6. Unknown effects are neither safe for speculative replay nor safe to move across a yield boundary by default.
7. Every Object-capable assignment path promotes the entire task to static; a dynamic continuation never serializes native Object references.

**Property tests:** adding an Object-producing path promotes static; unknown effect cannot be assigned pure; effect preservation holds across async lowering.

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

## Wait and simulation clock

1. Mlogly wait never emits native `WaitI`.
2. A `wait(duration)` deadline is evaluated once on entry: `deadline = @second + duration`; the loop compares `@second < deadline`.
3. `@second` is a double-valued Mlogly wall-clock source with tick-granularity observation; the documented language accuracy is ±1 tick (≈16.7 ms at 60 ticks/s).
4. L1 rejects any duration not proven finite and nonnegative with `WAIT_DURATION_NOT_FINITE`; zero is valid and completes immediately. Negative, NaN, Infinity and unproven ranges are compile-time diagnostics.
5. L8 warns with `WAIT_EXCEEDS_PRACTICAL_HORIZON` when a proven duration exceeds `compiler.conf.maxPracticalWait`.
6. Each syntactic/nested wait owns a unique deadline slot; slots are never aliased or reused by another wait node.
7. All wait/poll intervals are expressed in fractional seconds; `waitUntilPollTicks` is forbidden.
8. Mlogly's `@second` contract is wall-clock and advances during game pause. A target without a conforming provider does not implement the contract and must fail target verification. Stock upstream Mindustry's built-in `@second` currently derives from `state.tick / 60f` and freezes with paused simulation; it requires an adapter/mod capability to conform.
9. Dynamic timer waits are scheduler-suspended until deadline; static polling uses Processor Yield at every backedge and resumes from resident context. Dynamic waits additionally use RTOS Yield and timer queue.
10. Program-image size and per-tick runtime throughput are separate budgets.

**Property tests:** no timed WaitI reaches backend; mutating a duration source after entry leaves deadline unchanged; double clock comparison follows `@second < deadline`; target clock continues during pause; non-finite/negative/unproven duration is rejected; nested waits retain distinct non-aliased slots; no NaN/Infinity deadline reaches runtime; image-size accounting does not include repeated polling execution as generated code length.

## Effects, safe points and splitting preconditions

1. Safe points are selected from block-manifest `safePointAfter` policies only at CFG boundaries proven safe for liveness, effect ordering, serializer availability and exception-region policy. `always`, `afterCommit`, `never` and `conditional` have the exact semantics declared in the manifest contract.
2. Every potentially unbounded loop has a safe point/Processor Yield on each relevant backedge or fails with `UNBOUNDED_LOOP_WITHOUT_SAFEPOINT`. A plain jump instruction does not itself yield.
3. Every wait has an explicit timer/condition continuation transition.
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
