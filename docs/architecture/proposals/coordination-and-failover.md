# RTOS coordination, telemetry and static-clone proposals

**Status: PROPOSED.** These mechanisms are design candidates, not implemented guarantees. The claim and election algorithms below deliberately avoid claiming lock-free/CAS semantics that MLOG does not provide. Every implementation must be validated against a pinned game build and real multi-processor execution.

## 1. Dispatch slots and worker mailboxes

### Why optimistic claim-by-version is insufficient

A sequence of read → write → reread is not a compare-and-swap. It does not guarantee that only one contender can observe success.

Counterexample for slot version 12:

1. Worker A reads FREE/version=12.
2. Worker B reads FREE/version=12.
3. A writes CLAIMED/owner=A/version=13.
4. A rereads and sees its own values; A concludes that it owns the slot.
5. B, still acting on its stale read, writes CLAIMED/owner=B/version=13.
6. B rereads and sees its own values; B also concludes that it owns the slot.

Both workers may begin side effects. A version number detects some interleavings, but without an atomic conditional write it cannot make a multi-writer claim safe. Epoch does not change this proof.

### Proposed ownership model

Do not let workers race to claim a shared FREE slot. Use a single-writer scheduler/dispatcher for the dispatch state and separate single-writer result mailboxes:

- **Dispatch record / inbox:** only the active master writes it. It contains slotId, masterEpoch, dispatchSequence, state, taskId, instanceId, segmentId, targetProcessorId and continuationRef.
- **Worker result / outbox:** only the owning worker writes it. It contains workerProcessorId, masterEpoch, dispatchSequence, resultSequence, state, startedTick, completedTick, continuationRef and faultCode.
- **Scheduler state:** only the active master changes queue/slot ownership and increments dispatch generations.

The worker accepts a dispatch only when the target processor matches itself, the epoch is current, and dispatchSequence is newer than its last consumed sequence. It reports ACK/RUNNING/DONE/FAILED only in its own outbox. The worker never writes the master-owned dispatch record. The master never writes the worker-owned outbox; it consumes the result and publishes the next dispatch in the inbox.

Each dispatch generation is consumed at most once by a worker. Old completion records are ignored unless both masterEpoch and dispatchSequence match the currently outstanding assignment. A worker does not overwrite its outbox with a later result until the master has advanced the corresponding dispatch/ack sequence. This handshake prevents mailbox reuse from erasing an unconsumed completion.

### State transitions

The scheduler owns the dispatch state machine, for example:

FREE → ASSIGNED → ACKNOWLEDGED → COMPLETED

with failure/cancellation branches. DONE is a worker result, not a worker-side mutation of the scheduler's slot. After validating the result and continuation schema, the scheduler either frees the slot with a new generation or issues the next sequential segment.

This preserves the existing rule that segments of one dynamic instance execute sequentially. Parallelism is between different instances/work assignments, not adjacent segments of one instance.

### Backpressure and sizing

Number of dispatch slots and mailbox records is a deployment parameter derived from:
- worker count and number of concurrently in-flight instances;
- task/continuation descriptor size;
- bank/cell inventory after marker reservation;
- scheduler protocol overhead and memory budget.

If all slots are occupied, the scheduler leaves work READY in its source queue and applies explicit backpressure. It must not overwrite an in-flight assignment or silently drop a completion. Report QUEUE_FULL / DISPATCH_CAPACITY_EXHAUSTED, expose pending depth and retry after a result is consumed. Exact capacity and overflow policy require stress tests on the target game.

### Consequence

This is not a distributed lock and does not provide multiple independent schedulers. It relies on one active scheduler being the sole writer of dispatch state. Multiple masters require a separate, fenced ownership protocol; they cannot safely share one multi-writer claim table.

## 2. Processor load telemetry

### Available native values

- @tick is the map's tick count (60 ticks/second).
- @ipt is the processor's configured instruction allowance per tick. The documented base values are Micro=2, Logic=8 and Hyper=25; query the active game/mod rather than hardcoding these values.
- @counter is the next instruction position (program counter). It is mutable control-flow state, not a monotonic count of executed instructions.

Therefore counterExit - counterEntry is **not** a valid general instruction-delta metric: branches, loops, jumps, wraparound and explicit writes to @counter invalidate it. MLOG exposes no general hardware retired-instruction counter in this contract.

### Baseline telemetry

Each worker reports:
- processorId;
- reportSequence and masterEpoch;
- lastInvocationTick and lastCompletionTick;
- workUnitsCompleted over the report window;
- completedAssignments and failedAssignments;
- pendingAssignments / local mailbox state;
- faultFlags;
- ipt and the processor-profile/schema revision used to interpret it.

Derive:
- latencyTicks = lastCompletionTick - lastInvocationTick;
- throughputWorkUnitsPerTick = workUnitsCompleted / elapsedTicks;
- queue/backlog trend from pending and in-flight counts.

Ticks can be equal for very short work. Accumulate multiple iterations until the window spans at least one tick (or use a larger reporting window); do not divide by zero or manufacture sub-tick precision from @tick.

### Estimated instruction demand

The compiler already estimates the generated MLOG instruction cost of each task/segment. The scheduler can aggregate the estimate of completed work over elapsed ticks:

estimatedInstructionsPerTick = completedEstimatedInstructions / elapsedTicks

estimatedCapacityRatio = estimatedInstructionsPerTick / @ipt

These are explicitly **estimates**, not observed hardware utilization. The estimate must state its workload/cost-model revision. A software-inserted counter may count selected work units or instrumented code regions, but it adds instructions and is not a native retired-instruction counter.

### Calibration

A calibration pass may run representative, bounded benchmark workloads on each processor profile. Store benchmark ID, game/mod version, processor profile, measured work units/tick, estimated instruction cost and sample variance. Use the resulting coefficient only to normalize comparable workloads. Recalibrate when game/mod version, processor profile or compiler cost model changes, and periodically when observed throughput drifts.

@ipt is the native instruction allowance per tick; calibration does not turn it into a measurement of actual CPU utilization. World load and the benchmark's instruction mix can affect observed throughput. Use moving averages and variance, keep the raw measurements, and label all derived load values as estimated.

## 3. Master failover and fencing

### Why election-by-epoch alone is insufficient

Two candidates can both read the same old epoch, write their own claimant record, reread it before the other write, and each observe success. A stale master may also resume after a heartbeat timeout and continue writing. A monotonic epoch stored in shared memory is useful for detecting stale messages, but it is not itself a fencing primitive and does not prevent stale writers from changing shared state.

A heartbeat timeout means **SUSPECTED**, not **FENCED**.

### Proposed cold standby with an actual fence

1. Configure one active master and one ordered standby candidate per cluster. The standby owns no user dispatch work.
2. The standby monitors masterEpoch, heartbeat sequence and tick. Timeout moves the cluster to MASTER_SUSPECTED; it does not yet activate the standby.
3. Before promotion, the standby must prove that the old master cannot execute further instructions. A candidate in the permitted control range/link profile may attempt the game-side control enabled false operation against the old processor, then read back the processor's enabled state through a validated game/provider path. Current Mindustry source routes building control through ControlI and only executes a logic processor's instruction loop while that processor is enabled; normal link/range/team restrictions still apply. This is a **candidate fencing mechanism**, not yet a Mlogly guarantee.
4. If the old processor is physically absent, the game/provider must return authoritative absence. If the standby cannot control the old processor or cannot verify that it is disabled/absent, the cluster remains frozen/degraded and requires an external Agent API/mod/operator fence. It must not promote based only on elapsed time.
5. Only after fencing succeeds does the standby publish masterEpoch + 1, become the sole dispatch writer and run startup reconciliation.
6. The former master must remain disabled and may rejoin only through an explicit reset-to-standby protocol that reads the current epoch and clears stale local state.

If multiple standby candidates exist, they are a fixed ordered chain, not simultaneous contenders. Candidate N is eligible only after the previous active and candidate roles are fenced. A shared-memory masterClaim race is not used as leader election.

### Recovery contract

The new master does not resume a stale in-memory dispatch loop. It reconciles memory inventory, inboxes, outboxes, epochs and dispatch sequences.

An assignment left RUNNING by the old epoch is retried only when the task is replay-safe or a valid checkpoint proves the last completed side-effect boundary. Otherwise it becomes FAILED or OUTCOME_UNKNOWN with a diagnostic. Never infer that a side effect did not happen merely because its completion record is absent.

### Cost and OPEN points

Cold standby reserves a processor that does not contribute normal task throughput. Validate standby control range/linking, access permissions, read-back of enabled state, processor disable semantics, and behavior after block destruction/rebuild. Timeout thresholds must account for @tick and world update delays. Loss of both active and standby requires the next explicitly ordered and fenced candidate or operator intervention.

## 4. Static task clone allocation

### Compile/placement contract

A static task with threadCount = N requires N full independent instances and N compatible resident allocations. Allocation happens during compile/deployment planning, not as opportunistic runtime migration. It must not be silently reduced to fewer copies or converted to dynamic.

A logical static resident allocation records:
- taskId, instanceId and requested clone ordinal;
- assigned processorId and cluster;
- complete generated image or the relevant region of a composite image;
- estimated instruction budget including RTOS/dispatch overhead;
- resident local variable/context namespace, including native Object values;
- per-instance link profile and resolved physical bindings;
- allocation/profile revision and lifecycle state.

### Physical processor constraint

Do not interpret a resident slot as a guaranteed independent hardware executor. Current Mindustry logic processor implementation has one LExecutor per LogicBuild; that executor owns one instruction array and one @counter. Multiple independent static programs cannot simply be loaded as separate concurrent executors on one physical processor.

Baseline placement should therefore assume **one static task instance per physical processor** unless a generated composite MLOG image has been implemented and validated. Such a composite may multiplex multiple static instances only if it preserves each instance's Object references and local state in processor-resident variables, provides independent resident control-flow state, and proves that no native Object context is serialized through shared memory. It still shares one instruction budget and one executor. It is cooperative multiplexing, not simultaneous execution.

### Allocation failure

If requested N clones cannot all be placed, report STATIC_SLOT_UNAVAILABLE with requested count, available compatible allocations, candidate processors, per-processor instruction budget and link/capability mismatch. Default deployment is all-or-nothing. Partial deployment requires an explicit user policy; the system may not silently launch fewer copies.

If one deployed instance later loses a required link, mark that instance failed/degraded. Do not transparently migrate its native Object context to another processor. Whether healthy clones continue or the whole logical task is stopped is a task-level failure policy that must be explicit.

### OPEN

- Maximum static clone count per processor profile after measuring instruction budget and resident variable/Object behavior.
- Whether composite resident multiplexing is worth implementing.
- Whether standby reserves any static capacity for promoted management tasks.
- Whole-task stop versus degraded partial operation after one clone loses a link.
- Atomic all-or-nothing deployment across multiple processors.

## Validation matrix

| Proposal | Required proof before implementation is called safe |
|---|---|
| Single-writer dispatch + worker mailboxes | No multi-writer mutation of one record; stale sequence ignored; mailbox cannot overwrite unconsumed result; queue-full backpressure |
| Tick + estimated instruction telemetry | @tick sampling behavior, active @ipt values, no @counter-as-count, calibration variance and reporting overhead |
| Cold standby + fencing | Old master is verifiably unable to execute before epoch promotion; no split-brain after timeout, disable, destruction or re-enable |
| Static resident allocation | Actual one-executor model, native Object persistence, generated budget and link compatibility; explicit rejection on exhaustion |

These proposals preserve the core Mlogly rule: correctness and diagnosability take priority over optimistic concurrency claims or silent degradation.
