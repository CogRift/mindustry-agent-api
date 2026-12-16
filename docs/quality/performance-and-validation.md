# Performance, validation and maintainability

## No artificial product limits

Do not invent a fixed maximum project size, processor count, CodeSpace count or threadCount. Expose measured warnings based on actual browser, game, storage, memory topology and provider constraints. A limit returned by the active game/mod is different from an arbitrary Mlogly product cap.

## Mindustry instruction budget

Current upstream source snapshot inspected for this specification exposes LExecutor.maxInstructions = 1000. This refers to generated MLOG instruction/program size, not count of Blockly visual blocks. A Blockly block may expand to multiple instructions; scheduler/kernel code consumes budget too. @ipt is a separate per-tick instruction allowance, while @counter is the next instruction address/program counter. Query active game/mod profile at runtime.

Base Logic Wiki currently documents @ipt values Micro=2, Logic=8 and Hyper=25 instructions per tick. Treat these as versioned reference values, not hardcoded constants. @tick is elapsed map ticks at 60 ticks/second. @counter is mutable execution position and cannot be differenced to calculate executed instruction count in general.

## Load telemetry

Report latencyTicks, throughputWorkUnitsPerTick, completedAssignments, pendingAssignments, faultFlags, masterEpoch and reportSequence. Compiler-estimated instruction cost may be accumulated into estimatedInstructionsPerTick and normalized by active @ipt to produce estimatedCapacityRatio.

Do not label estimatedCapacityRatio as measured CPU utilization. Calibration is workload-specific and versioned; recalibrate when processor profile, game/mod build or compiler cost model changes. Accumulate short samples over a tick-safe window to avoid a zero @tick delta. Detailed rules: [coordination proposals](../architecture/proposals/coordination-and-failover.md#2-processor-load-telemetry).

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
- Master/slave dispatch mailbox: single-writer state ownership, stale sequence rejection, completion handshake and queue-full backpressure.
- Two-worker interleaving tests proving no worker can claim another worker's dispatch slot.
- Failover tests: heartbeat delay without promotion, active-master disable/read-back, epoch rollover, old-master re-enable, destruction and dual-loss cases.
- Static clone tests: per-processor instruction budget, link profile, Object persistence, all-or-nothing allocation and explicit partial mode.
- Load telemetry tests: @counter never used as executed-instruction delta; @ipt matches active processor profile; @tick zero-window behavior; calibration drift.
- Master/slave, watchdog, queue claim and recovery tests.
- Command cache invalidation across game/mod/API schema versions.
- Agent API idempotency, trace gaps, reconnect and permission checks.
- Source map diagnostics resolve original block IDs.
- UI token audit catches raw styles outside adapter.

## Observability

Record stage duration, cache hit/miss, emitted instruction count, per-processor instruction allowance, queue depth, dynamic context bytes, task instances, split count, segment handoffs, memory inventory state, watchdog age, estimated work throughput, estimated capacity ratio, calibration profile and Agent API latency.

## Quantitative thresholds — OPEN

Actual browser RAM budget, project warning thresholds, max trace retention defaults and debug latency objectives are OPEN until benchmarked on target hardware/browser and game/mod configurations.
