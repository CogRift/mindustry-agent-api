# RTOS, scheduler, master and slave contracts

## Source placement

- system/kernel/master — master/mega source and contract-facing templates.
- system/kernel/slave — slave/micro source and templates.
- system/rtos/scheduler — scheduler policies, queues, task states and dispatch protocol.
- system/rtos/watchdog — global watchdog policy.
- system/rtos/shared-memory — memory maps, context records and inventory.
- Firmware is top-level /firmware and is already compiled/ready code; it is not system/kernel source.

Scheduler is not embedded into kernel source. Master/slave consume versioned scheduler and memory contracts.

## Master / mega

Master occupies one dedicated processor within a cluster. Responsibilities: startup and system initialization; discovery/reconciliation of linked memory banks/cells; assign and verify memory markers/order; initialize RTOS memory regions and queues; start/stop task instances and worker programs; dispatch dynamic runnable instances/segments; preserve sequential continuation ordering; monitor worker heartbeat and load; run Global Watchdog; record failure/recovery telemetry.

Master is the sole writer of dispatch slots, scheduler queue ownership, dispatch generations and master epoch. It sends work through master-owned per-worker inbox records. Workers write only their own result/telemetry outboxes. The master validates the worker's masterEpoch + dispatchSequence before consuming a completion and issuing the next segment.

Do not use a multi-worker read/write/reread claim against one FREE slot: without CAS, the loser is not guaranteed to detect that it lost. Backpressure leaves work queued when inboxes/slots are full; it never overwrites in-flight work.

Master does not execute user task bodies unless a separately defined management operation is created. Its own generated MLOG size must fit its processor's instruction limit.

## Slave / micro

Slave runs assigned user program parts and reports to its own mailbox: last invocation/completion tick; completed work units; completed/failed assignment count; pending assignment count; current task/instance/segment IDs; dispatch sequence and epoch; fault/error state; heartbeat sequence.

Load is named throughput, latency and estimatedCapacityRatio, not CPU utilization. @counter is the next instruction position, not an instruction-execution counter. @ipt is the processor instruction allowance per tick. See [telemetry proposal](../architecture/proposals/coordination-and-failover.md#2-processor-load-telemetry).

Exact microprocessor measurement primitives must come from game registry. Where true CPU utilization is unavailable, the metric is called estimated load/throughput, not CPU percentage.

## Scheduler

Scheduler owns task states and queues: CREATED → READY → ASSIGNED → RUNNING → YIELDED/WAITING → READY → COMPLETED, plus STOPPED/FAILED. State transitions are versioned and written only by active master.

For dynamic task: Yield writes a complete continuation record; master assigns the next segment only after validating that continuation and its schema. Another processor may claim no shared slot; it executes only the dispatch assigned to its inbox. For static task: Yield changes scheduling state, but resident context stays on the pinned processor.

ThreadCount instances have unique instance IDs and independent local contexts. Scheduler can distribute runnable dynamic instances (for example 4/6) according to measured capacity. It does not multiply segment count into instance count.

## Global Watchdog

Global Watchdog tracks worker heartbeat sequence/age, master progress and scheduler liveness. It distinguishes slow, stalled, disconnected and failed. Thresholds depend on processor tick/time semantics and are configurable; no fixed timeout is accepted without target testing.

Recovery must be idempotent. A task may be retried only when its side effects are declared replay-safe or guarded by checkpoints. The watchdog must not duplicate a non-idempotent task after ambiguous completion.

## Master failover

Use one active master and an ordered cold-standby candidate. Heartbeat timeout means MASTER_SUSPECTED, not permission to promote. Epoch-based shared-memory election alone cannot prevent two writers. Standby must first fence the former master (candidate: disable it through a validated control enabled false operation and verify disabled state; otherwise require authoritative absence from provider/operator). Only then increment epoch and become sole dispatch writer.

If fencing cannot be proved, dispatch remains frozen/degraded. Reconciliation of old RUNNING assignments retries only replay-safe/checkpointed work; all ambiguous non-idempotent outcomes are FAILED/OUTCOME_UNKNOWN. The old master remains disabled and can rejoin only through reset-to-standby. See [failover proposal](../architecture/proposals/coordination-and-failover.md#3-master-failover-and-fencing).

## OPEN

- Exact memory read/write visibility and multi-position record validation under processor interleaving.
- Whether a non-privileged standby can reliably control and read back the active master within range/link constraints on all target processor profiles.
- Fencing behavior if active master and first standby are both lost.
- Multiple master clusters: discovery and cross-cluster super-memory coordination.
- Exact atomic claim/queue protocol is replaced by the proposed single-writer dispatch + worker mailbox protocol; its runtime timing and throughput need measurement.
- Available processor timing/load counters by processor kind; telemetry currently reports estimates rather than CPU percentage.
- Static resident allocation capacity and composite multiplexing feasibility.


## Timer queue and dynamic wait records — PROPOSED

Dynamic wait uses the Mlogly @second monotonic wall-clock domain. A timer entry must be versioned and include taskId, instanceId, waitKind, deadline/nextPollDeadline, resumeContinuationId, frame schemaVersion, dispatch identity and cancellation generation. Scheduler must not dispatch WAITING_TIMER before the deadline is reached, even while game simulation is paused. WAITING_CONDITION rechecks its condition at waitUntilPollSeconds intervals. Target must provide the wall-clock override capability; stock simulation-time @second is incompatible.

Static wait does not enter the RTOS timer queue: its processor remains pinned and executes one polling pass per execution slice. Yield Inserter inserts Processor Yield on every polling-loop backedge; the next deadline check resumes from resident @counter on the next slice. It must not spin through the whole @ipt allowance in one update.

## Mandatory scheduler telemetry memory fields — PROPOSED

The worker telemetry mailbox must expose at least:

- identity: processorId, taskId, instanceId, segmentId;
- dispatch fencing: masterEpoch, dispatchSequence, mailbox schemaVersion;
- progress: heartbeatSequence, progressSequence, lastInvocationTick, lastCompletionTick, lastYieldTick;
- work: workUnitsCompleted, completedAssignments, failedAssignments, pendingAssignments;
- queue/load: queueDepth and the calibrated estimatedCapacity/load metric with calibration profile/version;
- health: workerState, faultCode/error state and last state transition.

The master/scheduler additionally maintains timer queue depth, READY/WAITING counts, stale message count, last accepted worker progress and master liveness/epoch state. The minimum baseline telemetry fields remain distinct from optional @counter-delta sampling. @counter is the next instruction position, and delta is only a calibrated progress signal.

These fields are contract data, not a claim that shared-memory atomic writes exist. Worker ownership is limited to its own telemetry/result mailbox; master alone owns dispatch slots and scheduler queues.

## Reconciliation after failures — PROPOSED

1. Mark a worker or master SUSPECTED before declaring it lost.
2. Fence the former master before standby promotion. Epoch alone is not fencing.
3. Freeze dispatch if fencing cannot be proved.
4. For each old RUNNING assignment, use checkpoint and effectClass to determine whether replay is safe.
5. Return replay-safe/checkpointed work to READY; mark ambiguous non-idempotent outcomes FAILED/OUTCOME_UNKNOWN.
6. Remove/invalidate timer entries for cancelled or terminal instances; reject stale timer completions using generation/schema identity.
7. Record reconciliation decisions in telemetry and diagnostics.

The accepted single-writer master/worker mailbox rule is not replaced by a multi-worker read/check/write claim. See [proposed claim/reconciliation semantics](../compiler/proposed-contracts.md#8-runtime-integration) and [readiness checks](../compiler/architecture-readiness.md#5-live-game-specification-validation).


## Dynamic frame page allocator — PROPOSED

Dynamic contexts use the canonical named-section schema in [Frame schema](../runtime/frame-schema.md). Page configuration is `compiler.conf.sharedMemory.pageCells`: the count of Cell-capacity units (one unit = 64 numeric slots) in one logical page. The suggested initial profile is 32 units/page (2048 numeric slots). A Memory Bank (512 numeric slots) backs eight such units. Pages may be backed by Cells, Banks or multiple physical ranges.

- Frames are aligned to logical page boundaries and may span multiple pages.
- `frameRef`, `frameAddress` and header.frameBase are opaque logical page references, never physical link indexes or raw Cell/Bank indexes.
- Allocation never overlaps another region. Live-frame compaction requires an explicit quiesce/relocation/publish protocol.
- The allocator metadata/free-space map is mutated only by the designated serialized RTOS memory owner. This is distinct from task frame-section ownership.
- The owning task instance is the only writer of its frame sections. Scheduler reads header/directory for compatibility and dispatch decisions but does not mutate task sections.
- Recycled pages are zeroed before reallocation; owner/generation checks reject stale writes.

Frame allocation is separate from dispatch-slot ownership: master owns dispatch records/queues, each task instance owns its frame sections, and each worker owns its telemetry/result mailbox.

## Effect manifest and effect join consumption — PROPOSED

Each build pins the IDE block registry version, blockManifestVersion and effectSchemaVersion. L1 maps primitive block effects from family manifests. Composite effects use the canonical [effects.join.table.json](../compiler/effects.join.table.json). Yield Inserter consumes effect sets, safePointAfter, CFG/liveness and exception-region constraints. Task Splitter consumes the same effects for boundary/replay/cost decisions. Failover reconciliation consumes replayPolicy. Runtime never infers an effect from an operation name or UI label.
