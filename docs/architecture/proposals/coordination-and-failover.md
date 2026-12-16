# RTOS coordination, Worker dispatch, telemetry and allocation

**Status:** Master-controlled Task Instance assignment and Worker/context cardinality are **ACCEPTED** at the architecture level by ADR-0016. Lease/quorum, mailbox details, Worker placement and telemetry mechanisms remain **PROPOSED** until implementation and target validation.

## 1. Master-owned dispatch slots and Worker mailboxes

### Why worker-side optimistic claim is invalid

A sequence of read → write → reread is not compare-and-swap. Two Workers can both observe their own write and both believe they acquired the same FREE slot. MLOG has no CAS primitive in this contract. Therefore Workers must never race to claim a shared READY/FREE queue entry.

### Ownership model

- **Master-owned dispatch/inbox:** only the active Master Kernel writes Worker inboxes and dispatch records. A record identifies workerId, taskId, instanceId, segmentId/position, resumeContinuationId, contextRef, masterEpoch, lease identity, dispatchSequence and assignment state.
- **Worker-owned outbox:** only the target Worker writes its result/telemetry mailbox. It reports ACK/RUNNING/YIELDED/WAITING/DONE/FAILED, resultSequence, assignment identity and fault/progress fields.
- **Task Instance context:** context belongs to the instance. The Worker currently assigned to it is its exclusive writer until it completes Yield/handoff. Master reads identity/continuation metadata but does not write user variable state.
- **Scheduler ownership:** Master Kernel is the only writer of ready queues, assignment slots, Worker allocation records, dispatch generations, lease and master epoch.

A Worker consumes only an assignment addressed to its Worker ID and accepted against current lease/epoch and a new dispatchSequence. It never steals work or selects a Task Instance. The Master validates the Worker's result before changing scheduler state or issuing a later assignment.

### State transitions

The Master-owned state machine may use:

`READY → ASSIGNED → ACKNOWLEDGED → RUNNING → YIELDED/WAITING/DONE/FAILED`

A YIELDED result makes the Task Instance eligible for a later assignment after its context commit is validated. The Master chooses the next Worker/continuation and publishes a new assignment. A DONE result is not itself a Master-owned queue mutation.

### Task, Task Instance and Worker cardinality

- `threadCount` requests Worker resources allocated to a Task.
- Task Instances are separately created by start/spawn; every instance has an independent context.
- Segment count is created by compiler splitting and does not change either Worker count or Task Instance count.
- One Worker executes one Task Instance context at a time, but may serve multiple instances sequentially through context save/restore.
- One Task Instance is assigned to at most one Worker at a time.
- With one instance and two compatible Workers, Master assigns only one instance to the least-loaded compatible Worker. The second Worker is not assigned a duplicate.
- With two instances and one Worker, the Worker switches between their contexts at Yield.
- A Worker may be one processor or a processor group. Group topology is determined by compiler split/placement; grouping does not imply concurrent execution of sequential segments.

### Backpressure and sizing

Dispatch slot and mailbox count are deployment parameters derived from Worker count, in-flight assignments, context descriptor sizes and available shared memory. If no Worker inbox is available, the Master leaves work READY and applies backpressure. In-flight records are never overwritten. Report QUEUE_FULL / DISPATCH_CAPACITY_EXHAUSTED with pending depth and retry after the previous result is consumed.

## 2. Processor load telemetry

### Available native values

- `@tick` is the map simulation tick count and stops advancing while simulation is paused.
- `@ipt` is the processor instruction allowance per tick. Query the active game/processor profile rather than hardcoding values.
- `@counter` is the next instruction position, not a monotonic count of executed instructions.

Therefore counterExit - counterEntry is not a general retired-instruction metric. Branches, loops, jumps, wraparound and explicit writes to @counter invalidate it.

### Baseline Worker telemetry

Each Worker reports:
- workerId and processorIds[];
- reportSequence, masterEpoch and lease identity;
- lastInvocationTick, lastYieldTick and lastCompletionTick;
- workUnitsCompleted, completedAssignments and failedAssignments;
- pendingAssignments and inbox/outbox state;
- queueDepth, faultFlags and processor-profile/schema revision;
- estimated capacity/load metric with cost-model revision.

Derived latency and throughput are estimates over simulation-tick windows. Do not divide by zero when ticks are equal; aggregate a longer window. Label estimates as throughput/load/capacity, not actual CPU utilization unless the target exposes a true utilization metric.

### Calibration

Calibration may run representative bounded workloads per processor profile. Store benchmark ID, game build, processor profile, measured work units/tick, estimated instruction cost and sample variance. Recalibrate when game build, processor profile or compiler cost model changes and when observed throughput drifts.

## 3. Master lease, epoch and Worker quorum

### Limitation of epoch-only election

An epoch stored in shared memory is useful for rejecting stale messages, but it does not stop two writers by itself. A timeout is MASTER_SUSPECTED, not permission to promote a standby.

### Proposed lease + epoch + quorum protocol

1. One active Master Kernel owns dispatch; one ordered cold standby may observe state but does not assign user work.
2. The active Master renews a lease record tied to monotonically increasing `masterEpoch` and an expiry measured in simulation ticks.
3. Eligible Workers observe/acknowledge the lease/epoch. The required quorum size and membership are deployment/target parameters, not hardcoded universal values.
4. Standby may publish a higher epoch and take dispatch ownership only after the lease expires and the configured Worker quorum confirms the previous Master's lease is no longer current.
5. Workers reject assignments and results carrying an older epoch, expired lease or invalid dispatch identity.
6. If lease state, quorum membership or expiry is ambiguous, dispatch remains frozen/degraded. No promotion occurs.

**Safety boundary:** this is logical fencing, not physical processor fencing. A shared-memory lease cannot forcibly stop a stale Master from executing arbitrary MLOG instructions. To reject stale ownership safely, every Worker dispatcher, every scheduler-owned state transition and every protected side-effect boundary must validate the current lease/epoch token. A raw write that bypasses those checks is outside the guarantee. The design must not claim otherwise.

This design requires vanilla Mindustry-compatible MLOG only. No external watchdog mod or mandatory non-vanilla game modification is part of the safety mechanism.

## 4. Worker allocation and processor-group placement

A Worker allocation record identifies:
- workerId;
- processorIds[] (one processor or a compiler-planned group);
- compatible task/ExecutionClass profiles;
- instruction/program-size budgets including dispatcher, context and mailbox overhead;
- capabilities, links and physical bindings;
- allocation mode and revision.

Worker groups must not overlap in physical processor membership when treated as distinct Worker resources. A Task Instance may be assigned to only one Worker/group. Within a Worker, Task Instances are multiplexed sequentially. Split segments of one Task Instance remain sequential and execute only when their predecessor has yielded.

Allocation supports:
- **all-or-nothing:** do not activate the Task's Worker pool unless the requested Worker count can be allocated;
- **partial:** allocate the compatible subset and report allocated/requested counts.

Default is **partial**. Allocation uses **no-auto** scale-up: newly free processors do not silently increase Worker count. Explicit restart/reallocation is required.

Native Object-bearing Task Instances stay static and processor-affine. Since raw Object references cannot be serialized, sharing one static Worker between multiple Object-bearing instances requires a validated processor-local per-instance namespace. Until it exists, reject that allocation explicitly.

## 5. Recovery and replay

After Worker or Master failure:
1. Mark the component SUSPECTED before declaring it failed.
2. Reject stale inbox/outbox records by workerId, masterEpoch, lease identity and dispatchSequence.
3. Restore a Task Instance on another compatible Worker only after the prior Worker has stopped writing and its context generation is committed.
4. Retry only replay-safe/checkpointed work.
5. An ambiguous non-idempotent effect becomes FAILED/OUTCOME_UNKNOWN; absence of a completion record is not proof that the side effect did not happen.
6. Invalidate timer/ready records for terminal or cancelled instances by generation.

## 6. Validation matrix

| Contract | Required proof |
|---|---|
| Master-owned dispatch | No Worker-side shared-queue claim; inbox/outbox ownership is single-writer |
| Worker/context cardinality | One instance/two Workers assigns once; two instances/one Worker switches contexts without aliasing |
| Save/restore | Every compiler-derived may-write variable survives Yield; restore set covers continuation reads |
| Worker-group placement | Groups have valid topology and no overlapping physical processor membership |
| Lease + epoch + quorum | Stale dispatch/results are rejected; quorum disagreement freezes dispatch; no physical-fencing claim |
| Replay safety | Non-idempotent ambiguous work is not automatically repeated |
| Telemetry | @counter is not called retired-instruction count; estimated load carries calibration metadata |
