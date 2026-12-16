# ADR-0011: Mlogly wait clock and execution-class-specific Yield lowering

**Status: ACCEPTED for language semantics and vanilla MLOG lowering. Target timing/performance validation remains OPEN.**

## Context

Mlogly needs explicit wait semantics that cooperate with both static resident execution and dynamic context switching. Native Mindustry `WaitI` is not used.

## Decision

- Mlogly never emits native `WaitI`.
- Timed and condition waits lower to explicit polling state machines.
- `@second` is a double-valued simulation clock with tick granularity. It advances with simulation and pauses when the game is paused.
- `wait(duration)` captures `deadline = @second + duration` once on entry and completes on the first check for which `@second < deadline` is false. Observation accuracy is ±1 simulation tick (nominally ≈16.7 ms at 60 ticks/s).
- L1 rejects negative, non-finite or not-provably-finite durations with `WAIT_DURATION_NOT_FINITE`; zero is valid and completes immediately. L8 warns when a statically known duration exceeds `maxPracticalWait`.
- Long-wait diagnostics cover both per-iteration execution cost and total expected `@ipt` consumption, using thresholds from `compiler.conf`.
- Nested wait sites have distinct stable deadline slots.
- `wait until(condition)` reads a versioned snapshot. Effectful conditions are allowed and are re-evaluated on every poll; results are not cached across polls.
- Condition poll period defaults to one simulation tick. Precedence is per-pass configuration → project `compiler.conf` → built-in default.

## Static Yield behavior

A static Task is unsplittable and its Worker is dedicated to exactly one Task Instance. Each polling safe point:
- retains processor-resident execution position and scalar local state;
- does not serialize a context frame or write a context snapshot to shared memory;
- does not release the Worker to another Task or instance;
- continues/resumes the same static Task Instance using ordinary MLOG control flow.

Static fixed-size local arrays use their Task-owned data-memory allocation. Their contents remain there as ordinary Task data; Yield does not snapshot processor execution state into that allocation.

## Dynamic Yield behavior

A dynamic polling safe point:
1. writes every variable in the compiler-derived may-write set since the last context load;
2. persists `resumeContinuationId` and required loop/call/exception/finally/wait state;
3. commits the dynamic Task Instance context and publishes the Worker result/outbox;
4. transfers control to the Worker dispatcher.

The Master may then assign another READY instance of the same Task to that Worker. On resumption, the Worker loads the restore/read set and continues by `resumeContinuationId`. A Worker never accepts an assignment for a different Task definition.

## Vanilla dispatcher lowering

No mod-provided Processor Yield instruction/capability is required. Dynamic Yield uses ordinary MLOG control flow after context save and outbox publication. Static Yield uses ordinary MLOG control flow but remains bound to the same processor-resident instance and does not perform dynamic context save. A plain jump without the appropriate execution-class behavior is not Yield.

The jump is an internal handoff to the embedded dispatcher/safe-point path, not a hardware yield instruction. Native `WaitI`, `wait 0`, and mod-only processor-yield opcodes are not fallbacks.

## Trade-offs

- Polling consumes generated instructions and per-tick throughput.
- Simulation-time semantics mean waits stop progressing during game pause.
- Dynamic conservative save sets may write a value on paths where a conditional assignment did not occur; this avoids runtime dirty tracking and state loss.
- Static Worker exclusivity costs one Worker per active static copy but avoids unsafe context multiplexing.
- Versioned snapshots provide consistent condition reads at the cost of memory and publication overhead.

## Required validation

Verify double-valued tick observation, pause/resume behavior, deadline capture exactly once, ±1 tick completion bound, nested wait-slot isolation, per-pass poll precedence, effectful condition re-evaluation, versioned snapshot consistency, dynamic modified-variable save sets, static no-frame-write behavior and Worker dispatcher handoff under multiple queued dynamic instances. Verify that generated output contains no native `WaitI` and requires no mod-provided Yield primitive.
