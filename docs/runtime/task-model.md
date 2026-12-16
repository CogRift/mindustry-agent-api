# Task, Task Instance and Worker model

**Status: ACCEPTED.** This document is the normative high-level execution model. Exact native-Object context handling and processor-group sizing remain OPEN where stated.

## 1. Three independent entities

### Task

A **Task** is the logical program definition stored in a CodeSpace. It owns the code, execution class, compile configuration and requested Worker capacity. A Task definition is not itself a running execution context.

### Task Instance

A **Task Instance** is one launched execution of a Task. Each instance has a unique `instanceId`, lifecycle state, continuation position and independent variable context. Instances are created by task start/spawn/lifecycle operations; they are not created by `threadCount`.

Two instances of the same Task are independent executions. Their local variables and continuation state must not alias. Shared/global variables are separate language scopes and do not become instance-local merely because a Worker loads an instance context.

### Worker

A **Worker** is an execution resource assigned by the Master Kernel to run Task Instances. It consists of one physical processor or a group of processors. The compiler's task-splitting/placement plan determines the required processor topology: an unsplit task normally uses a one-processor Worker; a split task may require a Worker group spanning the processors assigned to its segment topology.

A Worker is **not** a copy of a Task, a Task Instance, or an independently cloned task program. It does not own a Task Instance's persistent context. It loads and executes one assigned instance context at a time and may later load another instance context.

## 2. threadCount and cardinality

The existing Task field `threadCount` denotes the requested number of Worker resources for that Task. It does not denote:
- the number of Task Instances to launch;
- the number of copies of the Task program;
- the number of sequential segments;
- the number of concurrent executions of one Task Instance.

Task Instance count is determined independently by task start/spawn operations. Segment count is determined by the compiler's splitting plan.

Consequences:

- **One ready instance, two Workers:** the Master Kernel assigns the instance to the least-loaded compatible Worker. The second Worker has no instance of this Task to execute and remains idle for this Task.
- **Two ready instances, one Worker:** the Worker executes one instance context, saves it at Yield, then loads the other instance context. The instances take turns; they do not execute simultaneously on that Worker.
- **Two ready instances, two compatible Workers:** the Master Kernel may assign one instance to each Worker, allowing independent execution.
- One Task Instance is assigned to at most one Worker at a time. One instance is never duplicated to fill extra Workers.

`threadCount` is a capacity/allocation request, not a promise that every Worker is busy. Worker allocation supports all-or-nothing and explicit partial allocation; the default is partial. Allocated Worker count is not automatically increased when resources later become available (`no-auto`).

## 3. Master-controlled assignment

The **Master Kernel** owns task lifecycle and dispatch. It creates/starts/stops instances, observes Worker load and compatibility, selects a Worker for each READY instance, and publishes an assignment to that Worker's inbox.

Workers never race to claim a shared queue slot, select an unassigned instance, or independently choose the next task. A Worker accepts only an assignment published for its Worker identity with a valid master epoch, lease and dispatch sequence.

For load balancing, the Master chooses the least-loaded compatible Worker among those allocated/eligible for the Task. Compatibility includes processor capabilities, link bindings, execution class and the Worker group's segment topology.

## 4. Context switching at Yield

Each Task Instance owns a persistent logical context, including its identity, `resumeContinuationId`, variable state and required control state. Context belongs to the instance, not to the Worker that happens to execute it.

For every scheduler-visible Yield:

1. The Worker reaches the compiler-generated safe point.
2. The compiler-generated save plan writes **all variables that may have been modified since that context was loaded** back to the instance context. The save set is derived during compilation from assignments, control-flow paths and transitive call/effect summaries. It is not discovered by scanning variables at runtime.
3. The continuation and required control state (for example loop/call/exception/wait state) are committed with the context update.
4. The Worker publishes its Yield/completion result to its own outbox and transfers control to its embedded dispatcher entry.
5. The Master Kernel chooses the next assignment. When an instance is assigned again, the Worker loads the portion of that instance context required by the selected continuation and resumes through `resumeContinuationId`.

The compiler may use a conservative save set: a variable that is assigned on only one possible branch is included whenever that branch can execute before the safe point. Writing back an unchanged prior value on a path that did not take the branch is safe. A variable must not be omitted merely because it is dead after the immediate continuation; the accepted rule is to persist every modified variable.

The restore/read set is separately derived by the compiler for the selected continuation. This allows a Worker to load only the context portion needed to resume while preserving the complete logical context in shared memory.

The processor's native `@counter` is not a Task Instance continuation and is not serialized as one. `resumeContinuationId` is a logical compiler continuation key resolved by the generated continuation table.

## 5. Worker dispatcher and vanilla MLOG lowering

Yield is implemented without a mod-provided processor instruction. The backend emits ordinary MLOG control flow that transfers execution to a generated Worker dispatcher entry after the context save and mailbox publication sequence.

The dispatcher consumes only Master-published assignments from that Worker's inbox. It does not implement worker-side task stealing or a competing scheduler. A plain cyclic jump without context save, result publication and dispatcher protocol is not a valid Yield.

Mlogly never emits native `WaitI`. Timed and condition waits lower to explicit polling state machines with the same dispatcher handoff at their safe points.

## 6. Static and dynamic execution classes

Execution class controls splitting and mobility; it does not redefine Task Instance or Worker cardinality.

### Static

- The program is not split.
- Its Worker is normally one compatible physical processor.
- The instance remains processor-affine and is not migrated to a different Worker.
- Yield still participates in Worker scheduling and persists the compiler-derived modified serializable state.
- Native Mindustry Object references are never written as raw pointers to shared numeric memory. Object-bearing instances remain bound to a compatible processor/Worker.

### Dynamic

- The compiler may split the program into a sequence of resumable segments at safe points.
- A Worker may therefore be a processor group whose member processors host the task's segment topology.
- Segments of one Task Instance execute sequentially; adjacent segments of the same instance are never concurrent.
- At segment handoff, the Worker persists the modified context and the Master assigns the next segment through the relevant Worker group.

## 7. Allocation and topology invariants

- Each allocated Worker has a stable `workerId` and an explicit set of physical processor IDs.
- Different simultaneously allocated Worker groups must not claim the same physical processor as independent resources.
- A Task Instance is never active on two Worker groups at once.
- One Worker may serve multiple Task Instances sequentially by loading a different context after Yield.
- Worker group membership is determined by compiler splitting/placement and verified against processor capability/link profiles.
- Partial allocation reports allocated/requested Worker counts. It does not silently create additional Workers later.
- Static Object affinity is preserved; a lack of a compatible Worker never justifies silently converting a static task to dynamic.

## 8. Native Object handling

Native Mindustry Object references (for example Building or Unit references) cannot be serialized as raw pointers into numeric shared memory. Object use continues to promote the Task to static and constrains Worker assignment to a compatible processor context.

The exact representation of per-instance Object values when multiple Task Instances share one static Worker is **OPEN**. Until that is specified and validated, the implementation must not claim that Object-bearing instances can be freely context-switched or migrated. It must either preserve their processor-local Object state in a validated per-instance slot model or reject the unsupported allocation with an explicit diagnostic.

## 9. Required scenarios

1. One Task Instance with two allocated Workers: exactly one least-loaded compatible Worker receives it.
2. Two Task Instances with one Worker: both contexts are independently saved/restored and the Worker alternates between them at Yield.
3. Two Task Instances with two Workers: Master assigns them independently when both are runnable.
4. A split dynamic instance: its segment chain remains sequential within its Worker group.
5. A stale or wrong-epoch Worker inbox record: the Worker rejects it without executing the instance.
6. A Yield whose preceding control flow may modify multiple variables: every compiler-derived write-set member is persisted, including conditionally written variables.
