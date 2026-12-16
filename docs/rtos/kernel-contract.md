# RTOS, Master Kernel, Worker and scheduler contracts

**Status:** Master-controlled assignment, static Worker exclusivity and dynamic context multiplexing are ACCEPTED at the architecture level. Static task-memory layout, mailbox timing, lease parameters and target performance remain subject to validation.

## 1. Source placement

- `system/kernel/master` — Master Kernel/mega source and contract-facing templates.
- `system/kernel/slave` — Worker/slave source and templates.
- `system/rtos/scheduler` — scheduler policies, queues, task states and dispatch protocol.
- `system/rtos/watchdog` — global watchdog policy.
- `system/rtos/shared-memory` — memory maps, Task memory records, dynamic contexts and inventory.
- Firmware is top-level `/firmware`; it is compiled/ready code and is not kernel source.

Scheduler policy is a separate RTOS component. The Master Kernel is its authoritative dispatch owner.

## 2. Entities and cardinality

- **Task** is the logical program definition.
- **Task Instance** is one running copy/activation, identified by `instanceId`.
- **Worker** is the execution resource assigned to one Task definition. It comprises one processor or a processor group determined by compiler splitting/placement.
- **Master Kernel** creates/controls Task Instance lifecycle and allocates/assigns Workers.

The Task field `threadCount` is the requested number of Worker resources. It is not dynamic Task Instance count or segment count.

A Worker never executes a different Task definition. Its instance policy depends on execution class:

- **Static:** one Worker is dedicated to exactly one Task Instance. It cannot execute another Task or another static instance. One active static copy consumes one Worker; three static copies require three Workers.
- **Dynamic:** one Worker is dedicated to one Task definition, but may execute multiple Task Instances of that same Task sequentially by saving and restoring their separate contexts. It executes at most one instance context at a time.

Task Instance count is independent of Worker count for dynamic Tasks. For static Tasks, Worker count is the upper bound on active copies and the allocation policy is one instance per Worker.

## 3. Master Kernel

The Master Kernel is the sole authority for Task lifecycle and Worker allocation/assignment. Responsibilities:

- initialize the RTOS and discover/reconcile the shared-memory inventory;
- initialize Task, Task Instance and Worker records, queues and mailboxes;
- allocate/validate Worker processor resources/groups against capabilities and link bindings;
- allocate/release Task-owned data memory and dynamic context pages;
- create, start, stop and cancel Task Instances;
- bind every static instance to a dedicated Worker and preserve that binding for the instance lifetime;
- select the least-loaded compatible Worker from a dynamic Task's Worker pool for each READY instance;
- publish dynamic assignments into the selected Worker's Master-owned inbox;
- validate Worker ACK/YIELDED/DONE/FAILED outbox records;
- preserve continuation and segment ordering;
- monitor Worker load, heartbeat, progress and faults;
- manage Master lease/epoch/quorum state and reconciliation.

The Master Kernel is the only writer of scheduler queues, dispatch records, Worker inboxes and Master ownership state. Workers never claim a shared READY slot, steal work or select unassigned instances.

A Worker is Task-affine: a Worker allocated to Task A can never be assigned Task B. For static Task A it is additionally instance-affine.

The Master does not execute user Task bodies. Its own MLOG image must fit its processor instruction limit.

## 4. Worker

A Worker has a stable `workerId`, a fixed `taskId` binding and one or more physical `processorIds`.

- An unsplit Task normally uses a one-processor Worker.
- A split dynamic Task may require a Worker group spanning the processors used by its sequential segment topology.
- Static Tasks are not split; their Worker is normally one compatible physical processor.

Each Worker:
- accepts only Master-published assignments addressed to its Worker ID and bound Task ID;
- executes no code belonging to another Task definition;
- for dynamic execution, loads the assigned Task Instance's required context portion and executes its continuation/segment;
- for dynamic execution, saves the compiler-derived modified-variable write set and required control state at Yield;
- for static execution, retains processor-resident execution state and does not serialize/snapshot it to a dynamic context frame at Yield;
- publishes applicable ACK/RUNNING/YIELDED/DONE/FAILED data only to its own result/telemetry outbox;
- returns to its generated dispatcher/safe point.

A static Worker's dispatcher/safe-point path must resume the same bound Task Instance. It cannot consume an assignment for a different Task/instance. A dynamic Worker dispatcher may accept a different Task Instance only when it has the same bound Task ID and its previous context handoff is committed.

Worker load is represented as measured/estimated throughput, latency, queue depth and capacity ratio; do not label it CPU utilization unless the target exposes a true utilization counter. Native `@counter` is the next instruction position, not an execution count. `@ipt` is the processor instruction allowance per tick.

## 5. Scheduler and instance state

The Master Kernel is the only writer of scheduler state:

`CREATED → READY → ASSIGNED → RUNNING → YIELDED/WAITING → READY → COMPLETED`

with STOPPED/FAILED/CANCELLED branches.

- Each Task Instance has its own identity and local state.
- Dynamic Task Instances have a resumable context and `resumeContinuationId`.
- Static Task Instances retain processor-resident execution state; they do not have a serialized continuation frame.
- Every assignment includes taskId, instanceId, workerId, dispatchSequence, masterEpoch/lease identity, segmentId when applicable, continuation reference and required link/capability profile.
- A static Task Instance is permanently bound to one Worker for its lifetime; no other instance may run on that Worker.
- A dynamic Task Instance is RUNNING on at most one Worker. Multiple instances of the same Task may be multiplexed sequentially by a Worker assigned to that Task.
- Worker count and Task Instance count are independent for dynamic Tasks; for static Tasks active instance count cannot exceed allocated Worker count.

Load balancing occurs only among Workers allocated to the same Task. The Master selects the least-loaded compatible Worker in a dynamic Task's Worker pool. It never moves a Worker between Task definitions.

## 6. Context, Task memory and Yield

### Static execution

Static Tasks do not save their execution context to shared memory at Yield. The processor retains execution position and scalar local execution state. The Worker remains dedicated to its single static Task Instance.

Static Task Instances may still own a Task memory allocation for data structures. Fixed-size local arrays are stored in that allocation because vanilla MLOG has no native array type. This allocation is a task-owned data region, not a resumable context frame, and is not a wholesale context snapshot at Yield. Its owner/lifetime/bounds/layout are tracked by the RTOS memory allocator.

### Dynamic execution

At each scheduler-visible dynamic Yield:

1. Compiler-generated safe-point code writes all variables that may have been modified since the current Task Instance context was loaded. This conservative may-write set includes conditional paths and transitive call/effect writes; runtime dirty-variable scanning is not required.
2. It updates `resumeContinuationId` and required loop/call/exception/finally/wait control state.
3. It commits the instance context and publishes a result to the Worker's outbox.
4. It transfers control to the Worker-local dispatcher.
5. The Master chooses another READY instance of the same Task for that Worker or later reassigns this instance to a compatible Worker after a complete handoff.

The compiler may separately minimize the restore/read set. Liveness must not remove modified values from persistent context. Native processor `@counter` is not a serialized dynamic continuation.

### Vanilla MLOG dispatcher

No mod-provided processor-yield primitive is required. Backend lowering uses ordinary MLOG control flow. For dynamic Tasks, context save/commit/outbox publication precede the dispatcher handoff. For static Tasks, the safe point preserves the same resident instance; it must not load another task context. Mlogly never emits native `WaitI`.

## 7. Task-owned memory and dynamic context

Task-owned data memory and dynamic continuation context are separate allocation classes.

- Static Task Instance data memory includes fixed-size local arrays and other compiler-described persistent data structures.
- Dynamic Task Instance context stores serializable locals and control state needed for migration/multiplexing.
- Shared/global/super regions remain separate.
- Every allocation records owner Task/instance, logical reference, size/layout, storage class/serializer, schema version and lifetime.
- Free/reuse requires the owner to be stopped and all Worker access quiesced; stale owner/generation writes are rejected.

## 8. Worker mailboxes and shared-memory ownership

MLOG multi-position reads/writes are not atomic and no CAS is assumed.

- **Master-owned inbox/dispatch record:** only Master writes it; identifies Worker, Task, instance, segment/continuation, masterEpoch, lease and dispatch sequence.
- **Worker-owned outbox:** only the owning Worker writes its result/telemetry.
- **Task Instance context:** only the currently assigned dynamic Worker writes dynamic variable/control sections. Static execution context is processor-resident and is not written as a frame.
- **Static Task data allocation:** its dedicated static Worker is the only runtime writer while the instance is active; Master/allocator owns allocation metadata, not array contents.
- **Scheduler queues and Worker allocation:** only active Master mutates assignment/ownership.

A Worker accepts only a matching Worker ID, bound Task ID, valid lease/epoch and newer dispatch sequence. Mailboxes are not reused until the Master has consumed the preceding result. Full queues apply backpressure; no in-flight record is overwritten.

Never use multi-worker read/write/reread claiming of one FREE slot. Version fields detect stale records but do not create CAS semantics.

## 9. Wait queues

Mlogly `@second` uses the simulation clock with tick granularity and pauses with the game. Timed/condition wait deadlines do not elapse during game pause.

Condition polling defaults to one simulation tick. Per-pass configuration overrides project `compiler.conf`, which overrides the built-in default. Versioned snapshots provide a consistent read view for `wait until`; effectful conditions are re-evaluated on every poll and not cached.

Dynamic WAITING instances are not made READY until the next simulation-clock poll/deadline. A static wait remains inside its same dedicated Worker and preserves resident execution state; the safe point must not turn it into a multiplexable context.

## 10. Recovery policy by execution class

- **Static Worker/instance loss:** the bound static Task Instance becomes FAILED. Its processor-resident execution position/scalar state was not serialized, so Master must not restore it on another processor or Worker. A restart is a fresh Task Instance with a new identity and a newly allocated dedicated Worker, never an implicit continuation resume.
- **Dynamic Worker loss:** restoration is permitted only from a committed, validated dynamic context after the former Worker has stopped writing. The replacement Worker must remain bound to the same Task definition.
- A Worker is never reassigned to a different Task definition as part of recovery.

## 11. Master lease, epoch and Worker quorum

Failover uses a lease plus monotonically increasing master epoch and Worker quorum. A heartbeat timeout alone does not grant ownership.

- The active Master renews a lease recorded with its epoch and expiry in the simulation-tick domain.
- Workers validate current lease/epoch before accepting assignments and protected result/state/effect transitions.
- A standby promotes only after lease expiry and required quorum confirmation.
- Ambiguous lease/quorum state fails closed: no promotion and no new assignments.
- A former Master with an old epoch is stale; assignments/results are rejected.

**Safety limitation:** shared-memory lease is logical fencing, not physical fencing. It cannot stop a stale processor from arbitrary unguarded MLOG writes. Every protected operation must validate the current token. No external watchdog mod or non-vanilla game modification is required.

## 12. Global Watchdog and telemetry

Global Watchdog tracks Worker heartbeat age, progress, Master lease renewal, scheduler liveness and quorum observations. Thresholds use simulation ticks and pause with simulation.

Each Worker reports workerId, taskId, processorIds, current instance/segment where applicable, dispatchSequence, masterEpoch/lease identity, heartbeat/progress sequence, invocation/yield/completion ticks, completed/failed counts, pending count, queue depth, estimated load/capacity and fault state.

## 13. OPEN / roadmap

- Exact processor-group composition and handoff for split dynamic tasks.
- Static Task memory ABI, fixed-array descriptor layout and bounds-check lowering.
- Lease duration, renewal cadence, quorum size and recovery thresholds for each target profile.
- Exact multi-position memory visibility validation under processor interleaving.
- Cross-cluster Task/Worker coordination.
- Target-specific throughput/load calibration.
