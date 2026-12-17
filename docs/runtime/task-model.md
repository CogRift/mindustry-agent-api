# Task, Task Instance and Worker model

**Status: ACCEPTED.** This is the normative execution model. Static Worker exclusivity, static Task data-memory separation, Object affinity and dynamic same-Task context multiplexing are accepted policy. The static-array ABI, exact dynamic Worker-group topology and target-specific low-level validation remain OPEN where stated.

## 1. Three entities

### Task

A **Task** is the logical program definition stored in a CodeSpace. It owns the program, execution class, compiler configuration and requested Worker count (`threadCount`). It is not itself a running execution.

### Task Instance

A **Task Instance** is one running copy/activation of a Task. It has a unique `instanceId`, lifecycle state, independent local state and, for dynamic execution, a persistent resumable context.

Task Instance count is created by start/spawn/lifecycle operations, subject to the static allocation rule below. Instances of the same Task do not share local state.

### Worker

A **Worker** is the execution resource assigned to a Task. It is one processor or a group of processors, depending on the compiler's splitting/placement plan. It is the executor of that Task, not a general-purpose pool that can run arbitrary Tasks.

A Worker is bound to one Task definition:
- It may never execute a different Task definition.
- A dynamic Worker may sequentially load different Task Instances of its own Task.
- A static Worker is dedicated to exactly one static Task Instance for its lifetime/allocation. It never switches to another Task Instance, including another copy of that Task.

A Worker is not a copy of the Task program by itself. A running static Task copy has one dedicated Worker; therefore requesting/creating three static copies requires three Workers.

## 2. threadCount and cardinality

The Task field `threadCount` requests the number of Worker resources allocated to that Task. It does not describe dynamic launch count or segment count.

The relationship depends on execution class:

| Dimension | Static Task | Dynamic Task |
|---|---|---|
| Worker binding | One Worker is dedicated to one Task Instance | Worker is dedicated to this Task, and may serve its Task Instances sequentially |
| Task Instance capacity | At most one active instance per allocated Worker; each static copy consumes one Worker | Instance count is independent of Worker count |
| Context at Yield | No context snapshot/save to shared memory; processor-resident execution state is retained | Compile-time modified-variable save set and control state are persisted |
| Migration | No migration; processor affinity is retained | Permitted only after complete context handoff and compatibility checks |
| Task splitting | Not split | May be split into sequential resumable segments; the Worker may be a processor group |

Consequences:

- **One static Task copy, one Worker:** that Worker executes only that copy. It cannot run another Task or another instance.
- **Three static copies, three Workers:** each Worker executes its own dedicated copy. No Worker multiplexes the copies.
- **Two dynamic instances, one Worker:** the Worker loads one instance context, runs a portion, saves it at Yield, then loads the other instance context. The same Worker may alternate between these instances because they belong to the same Task.
- **One dynamic instance, two Workers:** the Master assigns the instance to one compatible Worker; it is not duplicated to keep both busy. Any other Worker remains available for other instances of this same Task, but is not allowed to execute an unrelated Task.
- One Task Instance is never active on two Workers simultaneously.

Allocation supports all-or-nothing and explicit partial modes. Default is partial. `no-auto` prevents silent scale-up when processors later become free. For static Tasks, allocated Worker count is also the upper bound on concurrently running static copies.

## 3. Master-controlled assignment

The **Master Kernel** owns Task Instance lifecycle and dispatch.

- It creates/starts/stops instances.
- It allocates Workers to Task definitions and validates processor topology/capabilities/links.
- For a static Task, it binds each static instance to a dedicated Worker and does not reassign that Worker to another instance.
- For a dynamic Task, it selects a compatible, least-loaded Worker from that Task's Worker pool for each READY instance and publishes the assignment into that Worker's inbox.
- It validates Worker outbox records and maintains queues, epochs, leases and dispatch sequences.

Workers never claim shared queue slots, steal work or choose unassigned instances. A Worker accepts only an assignment published by the active Master and addressed to its Worker ID, Task ID and valid lease/epoch/sequence.

## 4. Yield and context behavior

### Static Task

Static execution retains its processor-resident execution state, including the native execution position and scalar local state. A scheduler-visible Yield does **not** serialize/snapshot this execution context to shared memory and does not make the Worker available to another Task or Task Instance.

Static Tasks may still own allocated Task memory for data structures. In particular, fixed-size local arrays are stored in the dedicated memory region allocated to that static Task Instance, because vanilla MLOG has no native array type. This Task memory is ordinary task data, not a saved execution-context frame. It is allocated/released with the Task Instance and remains owned by it for the lifetime of that instance.

### Dynamic Task

Each dynamic Task Instance owns a persistent logical context, including `instanceId`, `resumeContinuationId`, local variables and required control state.

At each scheduler-visible Yield:

1. The Worker reaches the compiler-generated safe point.
2. The compiler-generated save plan writes **all variables that may have been modified since that context was loaded** back to the instance context. The set is derived at compilation from assignments, control-flow paths and transitive call/effect summaries; it is not discovered by runtime scanning.
3. Continuation and required control state (loop/call/exception/wait state) are committed with the context update.
4. The Worker publishes its result to its own outbox and returns to its embedded dispatcher.
5. The Master selects the next dynamic instance of the same Task for that Worker. On a later assignment, the Worker loads the restore/read set for that continuation and resumes through `resumeContinuationId`.

The save set is a conservative may-write set. A variable that may be assigned on any path before Yield is included, including conditional and transitive writes. Liveness may narrow the restore/read set but must not remove modified persistent values. Native processor `@counter` is never serialized as a Task Instance continuation.

## 5. Vanilla MLOG dispatcher

Yield requires no mod-provided processor instruction. The backend emits ordinary MLOG control flow.

- For dynamic Tasks, the sequence saves context, publishes the result and transfers to the Worker dispatcher, which accepts only Master-published assignments for the same Task's Worker pool.
- For static Tasks, dispatcher/safe-point control retains the same dedicated Task Instance. It must not load a different Task or another instance. The processor-resident execution state is not copied into a shared-memory frame.

A plain cyclic jump without the appropriate execution-class safe-point behavior is not a valid Yield. Mlogly never emits native `WaitI`.

## 6. Task-owned memory

Task memory is distinct from dynamic continuation frames.

- Every Task Instance may request compiler-described data allocations.
- Static Task fixed-size local arrays are allocated in its dedicated Task memory region; array elements are accessed through the generated memory layout, not native MLOG arrays.
- Static Task memory is not a context snapshot and is not rewritten wholesale at Yield.
- Dynamic arrays/records that must survive Worker switching belong to the dynamic Task Instance context or another explicitly serialized allocation.
- Allocation records carry Task/instance owner, logical reference, size/layout, serializer/storage class, schema version and lifetime. Memory is released only after the owner has stopped and no Worker can access it.

Exact array descriptor ABI, allocator metadata layout and bounds-check lowering remain compiler/RTOS contracts to validate.

## 7. Processor topology and Object affinity

- An unsplit Task normally uses a one-processor Worker.
- A split dynamic Task may require a Worker group spanning the processors assigned to its sequential segment topology.
- Segments of one Task Instance execute strictly sequentially; Worker-group membership does not create concurrent copies of one instance.
- Distinct simultaneously allocated Worker groups must not claim the same physical processor as independent resources.
- Native Mindustry Object references cannot be serialized as raw pointers into shared numeric memory. An Object-bearing Task is static and processor-affine.
- Exact storage of several static instances' native Object values on different dedicated Workers is compatible with the model; per-instance native Object namespaces on a shared processor are not assumed. Object-bearing static Workers are exclusive, so their native Object state never needs to be multiplexed with a second instance.

Exact processor-group composition and split-member handoff remain OPEN roadmap validation items.

## 8. Required scenarios

1. One static instance / one Worker: dedicated execution; no shared-memory context save at Yield.
2. Three static copies / three Workers: one copy per Worker; no Worker can run a second task or instance.
3. Static fixed-size local array: allocated in the static Task Instance's Task memory region and remains there across yields without serializing the execution context.
4. Two dynamic instances / one Worker: independent contexts alternate with compile-time modified-variable save and continuation restore.
5. One dynamic instance / two Workers: exactly one Worker receives the assignment; no duplicate execution.
6. A split dynamic instance: its segment chain remains sequential within its Worker group.
7. A stale/wrong-epoch Worker inbox record is rejected.
8. Conditional and transitive writes are included in the dynamic context save set.
