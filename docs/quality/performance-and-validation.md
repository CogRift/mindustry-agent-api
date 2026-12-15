# Performance, validation and maintainability

## No artificial product limits

Do not invent a fixed maximum project size, processor count, CodeSpace count or threadCount. Expose measured warnings based on actual browser, game, storage, memory topology and provider constraints. A limit returned by the active game/mod is different from an arbitrary Mlogly product cap.

## Mindustry instruction budget

Current upstream source snapshot inspected for this specification exposes LExecutor.maxInstructions = 1000. This refers to generated MLOG instruction/program size, not count of Blockly visual blocks. A Blockly block may expand to multiple instructions; scheduler/kernel code consumes budget too. instructionsPerTick is separate throughput data. Query active game/mod profile at runtime.

## Web runtime

- Run compile, type inference, ZIP parsing and large graph analysis in Web Workers.
- Keep UI input/render loop independent from compiler jobs.
- IndexedDB for command schema snapshots and IDE-local preferences.
- Use incremental/streaming ZIP operations where library supports them.
- Virtualize large Explorer trees, MLOG documents, diagnostics and traces.
- Incrementally compile only changed dependency graph descendants.
- Cache per-stage results by source, libraries, compiler version, game/mod schema and processor profiles.
- Do not persist every intermediate on each keystroke. Source save remains recoverable and user-controlled; “rare save” applies to regenerable build intermediates, never to losing source edits.

## Architecture test matrix

- ZIP round-trip, path traversal and decompression bomb tests.
- Schema migration and unknown major read-only behavior.
- Stable Blockly block IDs and library references.
- Library DAG and version conflict checks.
- Type inference, union and Object → static promotion.
- super/global/local visibility and concurrent write protocol.
- Static tasks never split and never save/load context.
- Dynamic contexts save/restore on every Yield.
- threadCount N creates N isolated local contexts.
- Split segments of one instance execute sequentially.
- Greedy planner respects final generated instruction limits.
- Processor link quantity + concrete enumeration validation.
- Memory markers, missing blocks and no address-shift repair.
- Master/slave, watchdog, queue claim and recovery tests.
- Command cache invalidation across game/mod/API schema versions.
- Agent API idempotency, trace gaps, reconnect and permission checks.
- Source map diagnostics resolve original block IDs.
- UI token audit catches raw styles outside adapter.

## Observability

Record stage duration, cache hit/miss, emitted instruction count, per-processor budget, task queue depth, dynamic context bytes, task instances, split count, segment handoffs, memory inventory state, watchdog age and Agent API latency.

## Quantitative thresholds — OPEN

Actual browser RAM budget, project warning thresholds, max trace retention defaults and debug latency objectives are OPEN until benchmarked on target hardware/browser and game/mod configurations.
