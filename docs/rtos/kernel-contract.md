# RTOS, Master Kernel, Worker and scheduler contracts

**Status:** Master-controlled assignment and Worker/context cardinality are ACCEPTED high-level architecture. Mailbox timing, lease parameters and target performance remain subject to validation.

## 1. Source placement

- `system/kernel/master` — Master Kernel/mega source and contract-facing templates.
- `system/kernel/slave` — Worker/slave source and templates.
- `system/rtos/scheduler` — scheduler policies, queues, task states and dispatch protocol.
- `system/rtos/watchdog` — global watchdog policy.
- `system/rtos/shared-memory` — memory maps, context records and inventory.
- Firmware is top-level `/firmware`; it is compiled/ready code and is not kernel source.

Scheduler policy is a separate RTOS component. The Master Kernel is its authoritative dispatch owner and performs the actual Worker assignment.

## 2. Entities and cardinality

- **Task** is the logical program definition.
- **Task Instance** is one launched execution, identified by `instanceId`, with an independent context.
- **Worker** is one execution resource comprising one physical processor or a group of processors selected by the task-splitting/placement plan.
- **Master Kernel** creates/controls Task Instance lifecycle and assigns instances to Workers.

The Task field `threadCount` is the requested number of Worker resources allocated to that Task. It is not the number of Task Instances or program copies. Instances are created by start/spawn. Segments are created by compiler splitting.

A Worker runs at most one Task Instance context at a time. It may serve multiple instances sequentially by saving one context at Yield and loading another. One instance may be assigned to at most one Worker at a time. When a Task has one runnable instance and multiple Workers, the Master assigns it to the least-loaded compatible Worker; the remaining Worker does not receive a duplicate of that instance.

## 3. Master Kernel

The Master Kernel is the sole authority for task start/stop/spawn lifecycle and Worker assignment. Responsibilities:

- initialize the RTOS and discover/reconcile the shared-memory inventory;
- initialize task-instance records, Worker records, queues and mailboxes;
- allocate/validate Worker processor groups against processor capabilities and link bindings;
- create, start, stop and cancel Task Instances;
- select the least-loaded compatible Worker for each READY instance;
- publish assignments into the selected Worker's master-owned inbox;
- validate Worker ACK/YIELDED/DONE/FAILED outbox records;
- preserve continuation and segment ordering;
- monitor Worker load, heartbeat, progress and faults;
- manage master lease/epoch/quorum state and reconciliation.

The Master Kernel is the only writer of scheduler queues, dispatch records, Worker inboxes and master ownership state. Workers never claim a shared READY slot and never choose an unassigned Task Instance.

The Master does not execute user Task bodies. Its own MLOG image must fit its processor instruction limit.

## 4. Worker

A Worker has a stable `workerId` and one or more physical `processorIds`. A non-split task normally uses a single-processor Worker. A split dynamic task may require a Worker group spanning the processors used by the task's sequential segment topology.

Each Worker:

- accepts only dispatches published by the active Master for its Worker ID and current lease/epoch;
- loads the assigned Task Instance's required context portion;
- executes only the assigned continuation/segment;
- at Yield, persists every compiler-derived modified-variable write-set member and required control state;
- publishes ACK/RUNNING/YIELDED/DONE/FAILED only to its own result/telemetry outbox;
- returns to its generated dispatcher entry and waits for the next Master assignment.

A Worker dispatcher is not a second scheduler. It consumes only its own Master-written inbox and must not race with other Workers to claim work.

Worker load is represented as measured/estimated throughput, latency, queue depth and capacity ratio; do not label it CPU utilization unless the target exposes a true utilization counter. Native `@counter` is the next instruction position, not an execution count. `@ipt` is the processor instruction allowance per tick.

## 5. Scheduler and instance state

The scheduler owns state transitions, but the Master Kernel is the only writer:

`CREATED → READY → ASSIGNED → RUNNING → YIELDED/WAITING → READY → COMPLETED`

with STOPPED/FAILED/CANCELLED branches.

- Each Task Instance has its own context and `resumeContinuationId`.
- A Worker assignment includes taskId, instanceId, workerId, dispatchSequence, masterEpoch/lease identity, segmentId when applicable, continuation reference and required link/capability profile.
- A Task Instance cannot be RUNNING on two Workers simultaneously.
- Multiple instances assigned to one Worker are multiplexed sequentially. Yield saves the current instance context before the Worker loads another.
- Segments belonging to one dynamic instance are sequential. Worker groups may contain the processors needed by the split plan, but splitting does not create concurrent copies of the same instance.
- Worker count and Task Instance count are independent dimensions.

Load balancing occurs at the instance/assignment boundary, not by cloning a Task Instance. The Master selects the least-loaded compatible Worker among the Worker resources allocated to the Task.

## 6. Context save, restore and Yield

The Task Instance owns the logical context. The Worker currently assigned to that instance is its exclusive context writer until it yields or completes; the Master may inspect stable identity/continuation metadata but must not mutate user variables.

At each scheduler-visible Yield:

1. The compiler-generated safe-point code writes all variables that may have been modified since the most recent context load. This is a compile-time write set, including transitive call/effect writes and conditional paths; runtime scanning for dirty variables is not required.
2. It updates `resumeContinuationId` and the control state required for exact resumption.
3. It commits the instance context update and publishes a result to the Worker's outbox.
4. It transfers control to the Worker-local dispatcher entry.
5. The Master chooses and publishes the next assignment. The Worker restores the requested read set for that continuation.

Values not modified since the last load remain in the instance context and need not be rewritten. The compiler must not omit a modified variable merely because it is dead immediately after the next continuation. The compiler may separately minimize the restore/read set.

A native processor `@counter` is never the serialized continuation. The continuation table resolves `resumeContinuationId` to generated labels.

### Vanilla MLOG dispatcher lowering

No mod-provided processor-yield primitive is required. Backend lowering uses ordinary MLOG control flow to transfer to an embedded dispatcher entry after save/commit/publication. The dispatcher accepts only a Master-published assignment. A generic loop/jump without the save, commit and mailbox handoff is not a valid Yield. Mlogly never emits native `WaitI`.

## 7. Worker mailboxes and shared-memory ownership

MLOG multi-position reads/writes are not atomic and no CAS is assumed.

- **Master-owned inbox/dispatch record:** only the Master writes it. It carries Worker ID, taskId, instanceId, segment/continuation identity, masterEpoch, lease identity, dispatchSequence and state.
- **Worker-owned outbox:** only the owning Worker writes its result/telemetry. It carries Worker ID, taskId, instanceId, masterEpoch, lease identity, dispatchSequence, resultSequence, state, timestamps and fault information.
- **Task Instance context:** only the Worker currently assigned to that instance writes it. The Master does not mutate its variable sections.
- **Scheduler queues and Worker allocation:** only the active Master mutates ownership and queue state.

A Worker accepts only a matching Worker ID, valid lease/epoch and newer dispatch sequence. Stale or duplicate messages are rejected. Mailboxes are not reused until the Master has consumed the preceding result/sequence. Full queues apply backpressure; no in-flight record is overwritten.

Never use multi-worker read/write/reread claiming of one FREE slot. Version fields detect stale records but do not create CAS semantics.

## 8. Wait queues

Mlogly `@second` uses the simulation clock with tick granularity. It pauses when the game simulation is paused. Timer and condition-wait records use that same clock domain; a WAITING_TIMER instance is not made READY until its simulation-time deadline is reached. A paused game does not cause the deadline to elapse.

Condition polling defaults to one simulation tick. Per-pass configuration overrides project `compiler.conf`, which overrides the built-in default. Versioned snapshots provide a consistent read view for `wait until`; effectful conditions are re-evaluated on every poll and their result is not cached across polls.

## 9. Master lease, epoch and Worker quorum

Failover uses a lease plus monotonically increasing master epoch and Worker quorum. A heartbeat timeout alone does not grant ownership.

- The active Master periodically renews a lease recorded with its epoch and expiry in the simulation-tick domain.
- Workers validate the current lease/epoch before accepting an assignment and before accepting a completion or other Master-owned state transition.
- A standby observes lease expiry and obtains the required Worker quorum confirmation before publishing a new epoch and taking dispatch ownership.
- If lease state or quorum is ambiguous, dispatch fails closed: no promotion and no new assignments.
- A former Master with an old epoch is stale; its assignments/results are rejected by Workers and the current scheduler protocol.

**Safety limitation:** a shared-memory lease is logical fencing, not a physical mechanism that can stop an old processor from executing arbitrary MLOG writes. Every dispatch consumer and every protected state/effect boundary must validate the lease/epoch. The design must not claim protection for an unguarded raw write by a stale processor. No external watchdog mod or non-vanilla game modification is a required component.

Recovery retries only replay-safe/checkpointed work. An ambiguous non-idempotent operation becomes FAILED/OUTCOME_UNKNOWN rather than being automatically repeated.

## 10. Global Watchdog and telemetry

Global Watchdog tracks Worker heartbeat sequence/age, progress, Master lease renewal, scheduler liveness and quorum observations. It distinguishes slow, stalled, disconnected and failed. Thresholds are configurable and measured against simulation ticks; paused simulation does not advance these timers.

Each Worker reports at least: workerId, processorIds, taskId/instanceId/segmentId, dispatchSequence, masterEpoch/lease identity, heartbeatSequence, progressSequence, lastInvocationTick, lastYieldTick, lastCompletionTick, completed/failed assignment counts, pending count, queue depth, estimated capacity/load metric and fault state.

## 11. OPEN

- Exact worker-group composition and member-processor handoff for each split plan.
- Static Object-bearing Task Instance multiplexing: storage of per-instance native Object references on a pinned processor.
- Exact memory visibility and multi-position record validation under processor interleaving.
- Lease duration, renewal cadence, quorum size and recovery thresholds for each target profile.
- Behavior when both active Master and first standby are lost.
- Cross-cluster Worker/Task Instance coordination.
- Target-specific throughput/load calibration and maximum Worker-group capacity.
