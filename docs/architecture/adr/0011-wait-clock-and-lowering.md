# ADR-0011: Mlogly wait clock and polling lowering

**Status: ACCEPTED for language semantics and vanilla MLOG lowering. Target timing/performance validation remains OPEN.**

## Context

Mlogly needs explicit wait semantics that support context switching, compiler-generated safe points and vanilla Mindustry execution. Native Mindustry `WaitI` retains hidden executor state and is not used.

## Decision

- Mlogly never emits native `WaitI`.
- Both timed and condition waits lower to explicit polling state machines.
- A polling safe point persists the compiler-derived modified-variable write set and control state, publishes the Worker's result, then transfers control to the embedded Worker dispatcher using ordinary MLOG control flow.
- No mod-provided Processor Yield instruction/capability is required. A plain cyclic jump is not a Yield: the save/commit/dispatch handoff must occur before the dispatcher entry.
- `@second` is a double-valued simulation clock with tick granularity. It advances with simulation and pauses when the game is paused. Wait deadlines therefore do not elapse while the game is paused.
- `wait(duration)` captures `deadline = @second + duration` once on entry and completes on the first check for which `@second < deadline` is false. Observation accuracy is ±1 simulation tick (nominally ≈16.7 ms at 60 ticks/s).
- L1 rejects negative, non-finite or not-provably-finite durations with `WAIT_DURATION_NOT_FINITE`; zero is valid and completes immediately. L8 warns when a statically known duration exceeds `maxPracticalWait`.
- Long-wait diagnostics cover both per-iteration execution cost and total expected `@ipt` consumption, using thresholds from `compiler.conf`.
- Nested wait sites have distinct stable deadline slots.
- `wait until(condition)` reads a versioned snapshot. Effectful conditions are allowed and are re-evaluated on every poll; their results must not be cached across polls.
- Condition poll period defaults to one simulation tick. Precedence is per-pass configuration → project `compiler.conf` → built-in default.

## Vanilla dispatcher lowering

The generated Worker image contains a dispatcher entry that reads only its Master-owned inbox. A wait loop's safe point saves the instance state, publishes the result/outbox sequence, and jumps to that dispatcher. The Master Kernel later selects the next ready instance/continuation and writes the assignment into the Worker inbox. The dispatcher resumes only the assignment addressed to that Worker and validated against the current epoch/lease.

The jump is an internal handoff to the dispatcher, not a hardware yield instruction. Native `WaitI`, `wait 0`, and mod-only processor-yield opcodes are not fallbacks.

## Trade-offs

- Polling and context handoff consume generated instructions and shared-memory bandwidth.
- Simulation-time semantics mean waits stop progressing during game pause.
- Persisting all modified variables can write a conservative superset when a conditional branch did not execute; this favors correctness and deterministic context switching over minimum writes.
- Versioned snapshots provide consistent condition reads at the cost of memory and publication overhead.

## Required validation

Verify double-valued tick observation, pause/resume behavior, deadline capture exactly once, ±1 tick completion bound, nested wait-slot isolation, per-pass poll precedence, effectful condition re-evaluation, versioned snapshot consistency, modified-variable save sets, and Worker dispatcher handoff under multiple queued instances. Verify that generated output contains no native `WaitI` and requires no mod-provided Yield primitive.
