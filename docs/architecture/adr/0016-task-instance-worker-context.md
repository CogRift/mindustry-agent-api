# ADR-0016: Task Instance, Task-bound Worker and execution-class-specific Yield

**Status: ACCEPTED.** Exact static-array ABI, exact dynamic Worker-group composition and lease parameters remain OPEN for the corresponding roadmap/validation stages.

## Context

The earlier model conflated Task Instances, program copies and Workers. The corrected model requires a Worker to be an executor bound to a Task, with different instance policies for static and dynamic execution.

## Decision

### Entities and binding

- **Task:** logical program definition.
- **Task Instance:** one running copy/activation of a Task, with unique `instanceId` and independent local state.
- **Worker:** execution resource bound to exactly one Task definition. It consists of one physical processor or a processor group selected by compiler splitting/placement.
- **Master Kernel:** sole authority for Task lifecycle, Worker allocation and assignment.

A Worker never executes a different Task definition. It is not a general-purpose pool shared by unrelated Tasks.

### threadCount and cardinality

The Task field `threadCount` requests the number of Worker resources allocated to that Task. Segment count is determined independently by compiler splitting.

| Rule | Static | Dynamic |
|---|---|---|
| Worker binding | One Worker is dedicated to exactly one Task Instance | Worker is bound to one Task definition and can sequentially serve its instances |
| Instance count | Each active copy consumes one dedicated Worker; active copies cannot exceed allocated Worker count | Instance count is independent of Worker count |
| Worker multiplexing | Forbidden, even between instances of the same Task | Allowed sequentially between instances of the same Task |
| Different Task definition | Never | Never |
| Task splitting | Forbidden | May be split into sequential continuation segments |
| Migration | Forbidden; processor affinity | Only after complete context handoff and compatibility checks |

Examples:
- Three static copies require three Workers; each runs only its own copy.
- Two dynamic instances and one Worker: the Worker alternates between them by saving/restoring their separate contexts at Yield.
- One dynamic instance and two Workers: Master assigns it to only one Worker; it is not duplicated to occupy both.
- A Worker allocated to Task A never executes Task B.

Allocation supports all-or-nothing and explicit partial modes. Default is partial. `no-auto` prevents silent scale-up when processors later become free.

### Master assignment

Master Kernel creates/stops Task Instances and allocates Workers to Task definitions. For static Tasks, it binds one dedicated Worker to each active instance and preserves the binding for the instance lifetime. For dynamic Tasks, it selects a compatible, least-loaded Worker from that Task's Worker pool and publishes assignments into its inbox.

Workers never claim shared queue slots, steal work or select unassigned instances. Dispatch records and queues remain single-writer Master-owned state.

### Static execution and Task memory

A static Task retains its execution context on its dedicated processor. The native execution position (`@counter`) and scalar local execution state remain processor-resident.

Static Yield does **not** serialize/snapshot this execution context to shared memory. It does not release the Worker to another Task or Task Instance. The static safe-point/dispatcher path must resume the same bound instance.

Static Task Instances may still allocate a separate Task-owned data region. Fixed-size local arrays are stored there because vanilla MLOG has no native array type. This is ordinary persistent Task data, not a continuation frame and not a snapshot of execution state. The region is allocated/released with the Task Instance and remains exclusively accessible to its dedicated Worker.

### Dynamic context switching

Each dynamic Task Instance owns a persistent logical context with its variable state, `resumeContinuationId` and required control state.

At each dynamic scheduler-visible Yield, the Worker:

1. Writes all variables that may have been modified since the context was loaded. The compiler derives this conservative may-write set at compile time from assignments, CFG paths and transitive call/effect summaries. Runtime dirty-variable scanning is not required.
2. Persists continuation and required loop/call/exception/finally/wait control state.
3. Commits the instance context and publishes its result in the Worker-owned outbox.
4. Transfers control to its embedded dispatcher.
5. Accepts a later Master assignment for another instance only when that instance belongs to the same Worker-bound Task.

The restore/read set is computed separately. Liveness may reduce restoration work but cannot remove modified values from persistent context. Native processor `@counter` is never serialized as a dynamic continuation.

### Vanilla MLOG Yield lowering

No mod-provided Processor Yield instruction/capability is required.

- Dynamic Yield uses ordinary MLOG instructions for context save/commit, outbox publication and transfer to the Worker dispatcher.
- Static Yield keeps the same processor-resident instance. It performs no context-frame save and cannot accept a different instance assignment.

A plain cyclic jump without the appropriate execution-class safe-point behavior is not a valid Yield. Mlogly never emits native `WaitI`.

### Processor groups

A static Task is unsplit and normally uses one physical processor per Worker. A split dynamic Task may require a Worker group spanning its sequential segment topology. Segments of one Task Instance remain sequential and are not concurrent copies.

### Failure and restart semantics

- A static Worker failure transitions its bound static Task Instance to FAILED. Because the static execution context is processor-resident and is not serialized, it cannot be restored or migrated to another Worker.
- An explicit restart creates a fresh Task Instance with a new identity and a newly allocated dedicated Worker. It is not a continuation resume.
- A dynamic Task Instance may be restored on another compatible Worker only after the previous Worker has stopped writing and its dynamic context generation is committed/validated. The replacement Worker remains bound to the same Task definition.
- Worker recovery never changes the Worker's Task binding.


## Reason

Task and Worker ownership must remain explicit. Dynamic context switching enables one Task-bound Worker to multiplex independent instances of the same Task. Static execution instead relies on resident processor state and therefore requires exclusive Worker-to-instance binding. Separating static Task data memory from dynamic continuation frames supports fixed arrays without falsely introducing static context snapshots.

## Alternatives

- **One generic Worker pool for unrelated Tasks:** rejected; breaks Task affinity and allows one Worker to switch between unrelated programs.
- **Static Worker multiplexes instances:** rejected; static execution context is resident and not serialized, so another instance cannot safely replace it.
- **Static context frame on every Yield:** rejected; static keeps its native execution state on its dedicated processor.
- **Static local arrays kept only in processor registers:** rejected; vanilla MLOG has no native array abstraction; fixed arrays need a Task-owned data allocation.
- **Dynamic Worker permanently pinned to one Task Instance:** rejected; dynamic contexts are explicitly designed for sequential same-Task multiplexing.
- **Worker-side queue claim/work stealing:** rejected; MLOG has no CAS and read/write/reread claiming is unsafe.

## Cost and risks

- Static Worker exclusivity consumes one Worker per active static copy and cannot share that Worker with other instances.
- Static Task arrays need a separate memory allocator, descriptor ABI and bounds/initialization checks.
- Dynamic context save/restore and dispatcher code consume shared memory and execution budget.
- The compiler must derive correct dynamic may-write and restore/read sets, including conditional and transitive function effects.
- Master/Worker mailbox and lease validation remain on the execution critical path.
- Exact dynamic Worker-group composition and lease/quorum timing require final roadmap validation.

## Required tests

- One static instance / one Worker: dedicated execution and no frame write at Yield.
- Three static copies / three Workers: one copy per Worker, no cross-instance or cross-Task execution.
- Static fixed-size array: unique Task-owned allocation, correct reads/writes/bounds, no Yield snapshot.
- Two dynamic instances / one Worker: alternating contexts without state aliasing.
- One dynamic instance / two Workers: exactly one assignment and no duplicate execution.
- Dynamic Worker rejects an assignment for a different Task ID.
- Conditional/transitive dynamic writes survive Yield.
- Static Object values remain processor-local and bound to their exclusive Worker.
- Stale epoch/lease and dispatch sequence records are rejected.
