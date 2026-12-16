# ADR-0003: Static/dynamic task semantics

**Status: SUPERSEDED IN PART by [ADR-0016](0016-task-instance-worker-context.md).**

## Retained decisions

- Static tasks are unsplittable and remain processor-affine.
- Static execution state is processor-resident; static Yield does not serialize the execution context.
- Static fixed-size local arrays use a separate Task-owned memory allocation, not a continuation frame.
- Dynamic tasks may be divided into a sequential continuation-segment chain.
- Dynamic Task Instances can be multiplexed sequentially by a Worker bound to that same Task.
- Native Mindustry Object use promotes a Task to static because native Object references cannot be copied as raw numeric shared-memory values.

## Superseded decisions

The earlier interpretation of `threadCount` as Task Instance count for every execution class, Worker as a copied task program, and a shared Worker pool across unrelated Tasks is no longer normative.

The accepted model distinguishes Task, Task Instance and Task-bound Worker:

- `threadCount` is the requested number of Worker resources for a Task.
- Each active static Task Instance consumes one dedicated Worker; static Workers never multiplex instances.
- Dynamic Task Instance count is independent of Worker count; one dynamic Worker may sequentially serve multiple instances of its own Task.
- Workers never execute a different Task definition.
- Master Kernel is the sole assignment authority.
- Every dynamic scheduler-visible Yield persists the compiler-derived modified-variable set and control state. Static Yield retains resident state and performs no context-frame save.

See ADR-0016 and `docs/runtime/task-model.md` for the normative model.
