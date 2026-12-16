# ADR-0011: Mlogly wait clock and polling lowering

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Mlogly needs serializable wait semantics that work for both static and dynamic tasks. Native Mindustry WaitI retains hidden executor state and is not suitable as the common Mlogly wait representation.

## Proposed decision

- Mlogly never emits native WaitI for language-level wait.
- `wait(duration)` captures `deadline = @second + duration` once at entry and completes at the first check where `@second >= deadline`.
- All polling intervals use fractional seconds; the external condition polling field is `waitUntilPollSeconds`, not `waitUntilPollTicks`.
- Negative duration is immediate no-op; zero completes immediately; NaN/Infinity diagnose WAIT_DURATION_NOT_FINITE; extremely large finite values may trigger WAIT_EXCEEDS_PRACTICAL_HORIZON.
- Dynamic task waits save deadline + resumeContinuationId, enter WAITING_TIMER and are not dispatched before the deadline.
- Static task waits do not invoke RTOS yield; they run a busy polling loop and can consume the processor's available per-tick instruction allowance.
- Wait clock follows Mindustry simulation time exposed by @second, not host wall-clock. Current upstream derives @second from state.tick / 60f, while @time is also based on state.tick. Logic.update advances state.tick only in the non-paused game-update branch. This must be rechecked per supported build.

## Important upstream correction

An earlier draft incorrectly described @second as JVM Time.time / 1000, claimed binary64 precision and said waiting continues through game pause. Current upstream source instead calculates @second from state.tick / 60f. It is therefore float-rounded simulation time, not wall-clock. The game pause path does not advance state.tick in the inspected source.

References:
- [GlobalVars.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/GlobalVars.java)
- [Logic.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/core/Logic.java)
- [LogicBlock.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java)

The nominal cadence at 60 tick/s suggests approximately 1/60 second, but the ±1 tick bound is a validation target, not a cross-version guarantee. Float precision, game update cadence and scheduling delay must be measured.

## Trade-offs

- Loss: static tasks no longer benefit from native WaitI sleep behavior; they may consume the full per-tick execution allowance while waiting.
- Gain: wait has an explicit CFG/state-machine representation, deterministic deadline capture and a serializable continuation for dynamic tasks.
- Loss: game pause suspends simulation-clock wait.
- Gain: wait follows simulation time and is not affected by host system clock adjustments.
- Loss: in-flight duration cannot be changed by updating the source variable.
- Gain: deadline remains deterministic and serializable.

## Required validation

Measure @second behavior and float quantization, pause/resume behavior, fractional deadlines, wait duration edge cases, static throughput consumption, dynamic timer queue dispatch, nested waits and maximum practical horizon.

## Acceptance gate

Pin the supported Mindustry source/build, verify every wait boundary in live game, and approve measured accuracy/resource bounds before changing status to ACCEPTED.
