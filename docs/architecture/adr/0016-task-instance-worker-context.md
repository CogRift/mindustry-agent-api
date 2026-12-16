# ADR-0016: Task Instance, Worker and Master-controlled context dispatch

**Status: ACCEPTED.** Native Object context multiplexing and exact processor-group sizing remain OPEN.

## Context

The earlier model conflated Task Instances, program copies and Workers. It defined `threadCount` as the number of independent Task Instances and treated a Worker as a copy of a task program. That model could not express a Worker serving multiple instances sequentially or a Master selecting among different Worker resources.

## Decision

### Entities

- **Task:** logical program definition.
- **Task Instance:** one launched execution of a Task, with unique `instanceId`, lifecycle and independent context.
- **Worker:** an execution resource consisting of one physical processor or a group of processors determined by the compiler's split/placement plan.
- **Master Kernel:** sole authority for Task Instance lifecycle and Worker assignment.

A Worker is not a Task Instance or a cloned copy of the task's program. It loads the context of the instance assigned to it, executes the selected continuation, and may later load a different instance context.

### Cardinality

The existing Task field `threadCount` means the requested number of Worker resources allocated to that Task. Task Instance count is independent and is determined by start/spawn. Segment count is also independent and is determined by compiler splitting.

- One ready instance with two compatible Workers is assigned to the least-loaded Worker; the second Worker does not receive a duplicate copy of that instance.
- Two ready instances with one Worker are multiplexed sequentially on that Worker by saving and restoring their separate contexts.
- Two ready instances with two compatible Workers may run independently.
- One Task Instance is assigned to at most one Worker at a time.
- A Worker executes at most one Task Instance context at a time.

### Assignment authority

The Master Kernel creates/starts/stops Task Instances, selects the least-loaded compatible Worker and publishes the assignment into that Worker's inbox. Workers never claim a shared queue slot, steal work or select unassigned instances. Dispatch and queue state are single-writer Master-owned state.

### Context switching

Every Task Instance owns its own logical context in shared memory (subject to the native-Object affinity restriction). At a scheduler-visible Yield, the Worker:

1. Writes all variables that may have been modified since the context was loaded. The compiler derives this write set at compile time from assignments, CFG paths and transitive call/effect summaries. Runtime dirty-variable scanning is not required.
2. Persists the continuation and control state required for exact resumption.
3. Publishes its result in the Worker-owned outbox.
4. Transfers control to its embedded Worker dispatcher using ordinary MLOG control flow.

When the Master assigns an instance again, the Worker loads the context portion required by that continuation and resumes via `resumeContinuationId`. The compiler-derived restore/read set is distinct from the write set. Modified values are not omitted merely because they are dead immediately after the next continuation.

The native processor `@counter` is not serialized as a Task Instance continuation. Mlogly does not emit native `WaitI` and does not require a mod-provided Processor Yield instruction. A compiler-generated Yield consists of save/commit, result publication and control transfer to the dispatcher; a plain loop jump is insufficient.

### Task splitting and Worker groups

An unsplit task normally uses a single-processor Worker. A split dynamic task may require a Worker group comprising the processors assigned to its sequential segment topology. Segments of one Task Instance remain sequential and never execute concurrently. Worker groups are placement resources, not additional Task Instances.

Worker allocation supports all-or-nothing and explicit partial modes. Default is partial. Allocated Worker count is not automatically increased later (`no-auto`).

## Reason

Task Instance state must follow the logical execution, not a particular Worker. Decoupling contexts from Workers enables both load balancing across multiple Worker resources and cooperative multiplexing of multiple independent contexts on one Worker while keeping assignment centralized in the Master Kernel.

## Alternatives

- **threadCount = Task Instance count:** rejected; it conflates independent launches with execution capacity.
- **Clone the task program for each Worker and give each clone one permanent instance:** rejected; a Worker must be able to load different instance contexts over time.
- **Let Workers claim work from a shared queue:** rejected; MLOG has no CAS and read/write/reread claiming is unsafe.
- **Run one instance simultaneously on multiple Workers:** rejected; Task Instance continuation and side-effect order remain sequential.

## Cost and risks

- Context save/restore and dispatcher code consume shared memory and execution budget.
- The compiler must produce correct per-safe-point write and restore sets, including conditional writes and transitive function effects.
- Master/Worker mailbox and lease validation are on the execution critical path.
- Native Object references cannot be serialized as numeric pointers. Object-bearing instances remain processor-affine; exact per-instance Object storage when several such instances share one Worker is OPEN.
- Processor-group topology for split tasks requires placement validation and target measurements.

## Required tests

- One instance / two Workers: exactly one assignment to the least-loaded compatible Worker.
- Two instances / one Worker: alternating context save/restore without state aliasing.
- Two instances / two Workers: independent assignments with no duplicate execution.
- Conditional and transitive variable writes: every compiler-derived write-set member is persisted.
- Restore set: only values required by the continuation are loaded, without dropping values from persistent context.
- Master assignment: no Worker can execute an instance without a current Master-published inbox record.
- Segment chain: sequential continuation ordering within a Worker group.
- Stale epoch/lease: old dispatch and completion records are rejected.
