# ADR-0011: Mlogly wait clock and polling lowering

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Mlogly needs serializable wait semantics that work for both static and dynamic tasks. Native Mindustry WaitI retains hidden executor state and is not suitable as the common Mlogly wait representation.

## Proposed decision

- Mlogly never uses native WaitI as the timer implementation for language-level `wait(duration)`. A zero-duration `wait 0` may be emitted separately as Processor Yield when the target profile confirms that behavior.
- `wait(duration)` captures `deadline = @second + duration` once at entry and completes at the first check where `@second >= deadline`.
- All polling intervals use fractional seconds; the external condition polling field is `waitUntilPollSeconds`, not `waitUntilPollTicks`.
- Negative duration is immediate no-op; zero completes immediately; NaN/Infinity diagnose WAIT_DURATION_NOT_FINITE; extremely large finite values may trigger WAIT_EXCEEDS_PRACTICAL_HORIZON.
- Dynamic task waits save deadline + resumeContinuationId, enter WAITING_TIMER and are not dispatched before the deadline.
- Static task waits execute Processor Yield at each polling-loop backedge. The task remains resident and resumes from its processor-local @counter on the next update; it does not save a dynamic frame or invoke RTOS scheduling. Dynamic tasks additionally perform RTOS Yield and may sleep in the timer queue.
- Wait clock follows Mindustry simulation time exposed by @second, not host wall-clock. Current upstream derives @second from state.tick / 60f, while @time is also based on state.tick. Logic.update advances state.tick only in the non-paused game-update branch. This must be rechecked per supported build.

## Important upstream correction

An earlier draft incorrectly described @second as JVM Time.time / 1000, claimed binary64 precision and said waiting continues through game pause. Current upstream source instead calculates @second from state.tick / 60f. It is therefore float-rounded simulation time, not wall-clock. The game pause path does not advance state.tick in the inspected source.

References:
- [GlobalVars.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/GlobalVars.java)
- [Logic.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/core/Logic.java)
- [LogicBlock.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java)

The nominal cadence at 60 tick/s suggests approximately 1/60 second, but the ±1 tick bound is a validation target, not a cross-version guarantee. Float precision, game update cadence and scheduling delay must be measured.

## Trade-offs

- Loss: static tasks still execute a polling check every processor update and pay the check/yield/jump instruction cost; they do not get native timed-wait state.
- Gain: wait has an explicit CFG/state-machine representation, deterministic deadline capture and a serializable continuation for dynamic tasks.
- Loss: game pause suspends simulation-clock wait.
- Gain: wait follows simulation time and is not affected by host system clock adjustments.
- Loss: in-flight duration cannot be changed by updating the source variable.
- Gain: deadline remains deterministic and serializable.

## Required validation

Measure @second behavior and float quantization, pause/resume behavior, fractional deadlines, wait duration edge cases, static one-poll-per-slice behavior and instruction cost, dynamic timer queue dispatch, nested waits and maximum practical horizon. Verify zero-wait Processor Yield support for every target profile.

## Acceptance gate

Pin the supported Mindustry source/build, verify every wait boundary in live game, and approve measured accuracy/resource bounds before changing status to ACCEPTED.


## Processor Yield distinction

A cyclic `jump` does not yield by itself. The compiler's Yield Inserter must place an explicit Processor Yield operation on the loop backedge. This operation ends the current processor execution slice for both task classes. Static tasks keep resident state; dynamic tasks additionally serialize and hand off to RTOS. Current Mindustry target documentation describes `wait 0` as yielding on v8 Build 155 / target 8.1+, while older targets differ; the target registry must expose this capability and the backend must fail with `PROCESSOR_YIELD_UNSUPPORTED` if no supported lowering exists.
