# RTOS coordination, Worker dispatch, telemetry and allocation

**Status:** Master-controlled assignment, Task-bound Workers, static Worker exclusivity and dynamic same-Task multiplexing are **ACCEPTED** at the architecture level by ADR-0016. Mailbox details, allocation ABI, processor-group topology and telemetry mechanisms remain **PROPOSED** until implementation and target validation.

## 1. Master-owned dispatch slots and Worker mailboxes

### Why worker-side optimistic claim is invalid

A sequence of read → write → reread is not compare-and-swap. Two Workers can both observe their own write and both believe they acquired the same FREE slot. MLOG has no CAS primitive in this contract. Therefore Workers must never race to claim a shared READY/FREE queue entry.

### Ownership model

- **Master-owned dispatch/inbox:** only the active Master Kernel writes Worker inboxes and dispatch records. A record identifies workerId, boundTaskId, instanceId, segmentId/position when dynamic, resumeContinuationId/contextRef when dynamic, masterEpoch, lease identity, dispatchSequence and assignment state.
- **Worker-owned outbox:** only the target Worker writes its result/telemetry mailbox. It reports ACK/RUNNING/YIELDED/WAITING/DONE/FAILED, resultSequence, assignment identity and fault/progress fields.
- **Dynamic Task Instance context:** context belongs to the dynamic instance. The Worker currently assigned to it is its exclusive writer until it completes Yield/handoff. Master reads identity/continuation metadata but does not write user variable state.
- **Static Task data allocation:** static arrays and other Task-owned data live in a separate allocation owned by taskId + instanceId. Its dedicated Worker may update the data values; Master/allocator owns allocation metadata and lifetime, not ordinary data writes.
- **Scheduler ownership:** Master Kernel is the only writer of ready queues, assignment slots, Worker allocation records, dispatch generations, lease and master epoch.

Every Worker is permanently bound to one Task definition. It never accepts a dispatch for another Task ID.

### State transitions

The Master-owned state machine may use:

`READY → ASSIGNED → ACKNOWLEDGED → RUNNING → YIELDED/WAITING/DONE/FAILED`

A dynamic YIELDED result makes that Task Instance eligible for a later assignment after its context commit is validated. The Master may assign a different READY instance **of the same Task** to that Worker. A static Yield retains the same Task Instance and does not make the Worker available to any other instance.

A DONE result is not itself a Master-owned queue mutation. The Master validates the outbox result and performs the next scheduler state transition.

### Task, Task Instance and Worker cardinality

- `threadCount` requests Worker resources allocated to one Task definition.
- Task Instances are created by start/spawn; segment count is created by compiler splitting.
- Every Worker is bound to one Task definition and never executes a different Task.
- **Static:** one Worker is dedicated to exactly one static Task Instance for its lifetime. Static Workers never multiplex instances, even of the same Task. Three concurrent static copies require three Workers.
- **Dynamic:** one Worker executes one Task Instance at a time, but may serve multiple instances sequentially when they belong to the Worker's bound Task.
- One Task Instance is active on at most one Worker at a time.
- One dynamic instance with two compatible Workers is assigned to only one; it is not duplicated to keep both busy.
- Two dynamic instances with one Worker alternate on that Worker at Yield through independent context save/restore.
- A Worker may consist of one processor or a processor group. Group topology applies to split dynamic Tasks; group membership does not make sequential segments concurrent.

### Backpressure and sizing

Dispatch slot and mailbox count are deployment parameters derived from Worker count, in-flight assignments, context/data descriptor sizes and available shared memory. If no Worker inbox is available, the Master leaves dynamic work READY and applies backpressure. In-flight records are never overwritten. Report QUEUE_FULL / DISPATCH_CAPACITY_EXHAUSTED with pending depth and retry after the previous result is consumed.

A static instance with no dedicated compatible Worker or no Task data allocation is not started. It is not silently multiplexed onto another static Worker.

## 2. Processor load telemetry

### Available native values

- `@tick` is the map simulation tick count and stops advancing while simulation is paused.
- `@ipt` is the processor instruction allowance per tick. Query the active game/processor profile rather than hardcoding values.
- `@counter` is the next instruction position, not a monotonic count of executed instructions.

Therefore counterExit - counterEntry is not a general retired-instruction metric. Branches, loops, jumps, wraparound and explicit writes to @counter invalidate it.

### Baseline Worker telemetry

Each Worker reports:
- workerId, boundTaskId and processorIds[];
- dedicatedInstanceId for static Workers; current instance/segment for dynamic Workers;
- reportSequence, masterEpoch and lease identity;
- lastInvocationTick, lastYieldTick and lastCompletionTick;
- workUnitsCompleted, completedAssignments and failedAssignments;
- pendingAssignments and inbox/outbox state;
- queueDepth, faultFlags and processor-profile/schema revision;
- estimated capacity/load metric with cost-model revision.

Derived latency and throughput are estimates over simulation-tick windows. Do not divide by zero when ticks are equal; aggregate a longer window. Label estimates as throughput/load/capacity, not actual CPU utilization unless the target exposes a true utilization metric.

Calibration may run representative bounded workloads per processor profile. Store benchmark ID, game build, processor profile, measured work units/tick, estimated instruction cost and sample variance. Recalibrate when game build, processor profile or compiler cost model changes and when observed throughput drifts.

## 3. Master lease, epoch and Worker quorum

### Limitation of epoch-only election

An epoch stored in shared memory is useful for rejecting stale messages, but it does not stop two writers by itself. A timeout is MASTER_SUSPECTED, not permission to promote a standby.

### Proposed lease + epoch + quorum protocol

1. One active Master Kernel owns dispatch; one ordered cold standby may observe state but does not assign user work.
2. The active Master renews a lease record tied to monotonically increasing `masterEpoch` and an expiry measured in simulation ticks.
3. Eligible Workers observe/acknowledge the lease/epoch. The required quorum size and membership are deployment/target parameters deferred to the final roadmap validation stage.
4. Standby may publish a higher epoch and take dispatch ownership only after the lease expires and the configured Worker quorum confirms the previous Master's lease is no longer current.
5. Workers reject assignments and results carrying an older epoch, expired lease or invalid dispatch identity.
6. If lease state, quorum membership or expiry is ambiguous, dispatch remains frozen/degraded. No promotion occurs.

**Safety boundary:** this is logical fencing, not physical processor fencing. A shared-memory lease cannot forcibly stop a stale Master from executing arbitrary MLOG instructions. To reject stale ownership safely, every Worker dispatcher, every scheduler-owned state transition and every protected side-effect boundary must validate the current lease/epoch token. A raw write that bypasses those checks is outside the guarantee. The design must not claim otherwise.

This design requires vanilla Mindustry-compatible MLOG only. No external watchdog mod or mandatory non-vanilla game modification is part of the safety mechanism. Exact lease duration, renewal cadence and quorum parameters are final-roadmap validation items, not prerequisites for starting earlier implementation phases.

## 4. Worker allocation and processor-group placement

A Worker allocation record identifies:
- workerId;
- boundTaskId;
- dedicatedInstanceId for static Workers;
- processorIds[] (one processor or a compiler-planned group);
- compatible execution profile, capabilities, links and physical bindings;
- instruction/program-size budgets including dispatcher, data-access/context and mailbox overhead;
- allocation mode and revision.

**Static allocation**
- One static Task Instance requires one exclusive Worker.
- A static Worker cannot host another instance or Task definition.
- Static Tasks are not split; their Worker normally contains one physical processor.
- A static Task data region (including fixed-size arrays) is separately allocated and is not a continuation frame.

**Dynamic allocation**
- A dynamic Worker pool is bound to one Task definition.
- Dynamic Workers may serve that Task's instances sequentially through committed context save/restore.
- A split dynamic Task may require a Worker group across multiple processors. Exact group topology and member handoff are deferred to final-roadmap validation.
- Distinct simultaneously allocated Worker groups must not overlap in physical processor membership.

Allocation supports:
- **all-or-nothing:** do not activate the Task's Worker allocation unless the requested Worker count can be allocated;
- **partial:** allocate the compatible subset and report allocated/requested counts.

Default is **partial**. Allocation uses **no-auto** scale-up: newly free processors do not silently increase Worker count. Explicit restart/reallocation is required.

Native Object-bearing Task Instances are static and processor-affine. Each has a dedicated Worker, so its native Object values remain processor-local and never need to be serialized or multiplexed with another instance.

## 5. Recovery and replay

After Worker or Master failure:

1. Mark the component SUSPECTED before declaring it failed.
2. Reject stale inbox/outbox records by workerId, boundTaskId, masterEpoch, lease identity and dispatchSequence.
3. **Static Worker loss:** the bound static Task Instance becomes FAILED because its execution context was processor-resident and was not serialized. Do not restore or migrate it to another Worker. Any restart must be an explicit fresh Task Instance/start with a new dedicated Worker; it must not pretend to resume the old continuation.
4. **Dynamic Worker loss:** restore a Task Instance on another compatible Worker only after the prior Worker has stopped writing and its dynamic context generation is committed/validated. The replacement Worker must be bound to the same Task definition.
5. Retry only replay-safe/checkpointed work. An ambiguous non-idempotent effect becomes FAILED/OUTCOME_UNKNOWN; absence of a completion record is not proof that the side effect did not happen.
6. Invalidate timer/ready records for terminal or cancelled instances by generation.
7. Never reassign a Worker to a different Task definition during recovery.

## 6. Validation matrix

| Contract | Required proof |
|---|---|
| Master-owned dispatch | No Worker-side shared-queue claim; inbox/outbox ownership is single-writer |
| Worker Task affinity | Worker rejects dispatch with a Task ID different from its binding |
| Static exclusivity | One static instance per Worker; no instance/task switch at Yield; no frame writes |
| Static recovery | Lost static Worker marks instance FAILED; no resume/migration is attempted |
| Static Task memory | Fixed arrays use a dedicated region; bounds, ownership and lifetime are enforced independently of Yield |
| Dynamic context switching | Two same-Task instances alternate on one Worker without aliasing |
| Dynamic placement | One instance/two Workers creates one assignment, not a duplicate |
| Dynamic save/restore | Every compiler-derived may-write variable survives Yield; restore set covers continuation reads |
| Worker-group placement | Groups have valid topology and no overlapping physical processor membership |
| Lease + epoch + quorum | Stale dispatch/results are rejected; quorum disagreement freezes dispatch; no physical-fencing claim |
| Replay safety | Non-idempotent ambiguous work is not automatically repeated |
| Telemetry | @counter is not called retired-instruction count; estimated load carries calibration metadata |
