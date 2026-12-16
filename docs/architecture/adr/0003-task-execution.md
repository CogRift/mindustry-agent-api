# ADR-0003: Static/dynamic task semantics

**Status: SUPERSEDED IN PART by [ADR-0016](0016-task-instance-worker-context.md).**

## Retained decisions

- Static tasks are unsplittable and remain processor-affine.
- Dynamic tasks may be divided into a sequential continuation-segment chain.
- Native Mindustry Object use promotes a Task to static because native Object references cannot be copied as raw numeric shared-memory values.
- Segments of one Task Instance are never concurrent.

## Superseded decisions

The earlier interpretation of `threadCount` as Task Instance count, one resident program copy per static instance, and static Yield without context switching is no longer normative. The accepted model distinguishes Task, Task Instance and Worker:

- `threadCount` is the requested Worker count for a Task.
- Task Instances are created independently by start/spawn and each owns a context.
- A Worker is one processor or a processor group; it can load contexts of different instances at different times.
- Master Kernel assigns instances to Workers. Workers do not claim work.
- Every scheduler-visible Yield persists all compiler-derived modified serializable variables and returns to the Worker dispatcher.

See ADR-0016 and `docs/runtime/task-model.md` for the normative model. Native Object state remains processor-affine; per-instance Object-context multiplexing is OPEN.
