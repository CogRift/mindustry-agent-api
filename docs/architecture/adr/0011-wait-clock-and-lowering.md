# ADR-0011: Mlogly wait clock and polling lowering

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Mlogly needs serializable wait semantics that work for both static and dynamic tasks. Native Mindustry WaitI retains hidden executor state and is not suitable as the common Mlogly wait representation.

## Proposed decision

- Mlogly never emits native `WaitI` anywhere in generated output. Processor Yield is a separate typed operation requiring its own target-supported primitive.
- `wait(duration)` captures `deadline = @second + duration` once at entry and completes at the first check where `@second < deadline` becomes false. Comparison is floating-point, operands are double-valued.
- All polling intervals use fractional seconds; the external condition polling field is `waitUntilPollSeconds`, not `waitUntilPollTicks`.
- L1 rejects durations not proven finite and nonnegative with `WAIT_DURATION_NOT_FINITE`; zero is valid and completes immediately. L8 warns `WAIT_EXCEEDS_PRACTICAL_HORIZON` when duration exceeds `compiler.conf.maxPracticalWait`.
- Dynamic task waits save deadline + resumeContinuationId, enter WAITING_TIMER and are not dispatched before the deadline.
- Static task waits execute explicit Processor Yield at every polling-loop backedge. The task remains resident and resumes from its processor-local `@counter` on the next execution slice; there is no frame save, migration or RTOS scheduling. Dynamic tasks additionally save the frame, perform RTOS Yield and may sleep in the timer queue.
- The Mlogly language contract defines `@second` as a double-valued wall-clock source with tick-granularity observation and ±1 tick accuracy; it continues while the game is paused. The target must expose a conforming provider under the Mlogly `@second` symbol.

## Important upstream correction

Important target compatibility note: current stock Mindustry upstream calculates its built-in `@second` as `state.tick / 60f`; `state.tick` is a double accumulator and is advanced only in the non-paused game-update branch. Therefore the stock built-in has double numeric representation but simulation-clock pause behavior; it does not satisfy the Mlogly wall-clock-while-paused contract by itself. A clock-provider adapter/mod capability must expose the required wall-clock value under the Mlogly `@second` alias. The language decision is resolved; provider conformance is an implementation requirement, not an open semantic choice.

References:
- [GlobalVars.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/GlobalVars.java)
- [Logic.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/core/Logic.java)
- [LogicBlock.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java)

The language contract documents accuracy as ±1 tick (≈16.7 ms at nominal 60 ticks/s). L1 rejects duration not proven finite and nonnegative; L8 warns above maxPracticalWait. Each nested wait has a distinct, non-reused deadline slot. Target adapter conformance and live-game accuracy remain acceptance checks.

## Trade-offs

- Loss: static tasks execute one deadline check and a Processor Yield per polling slice instead of a native timed wait; generated check/yield instructions consume measured per-slice budget.
- Gain: wait has an explicit CFG/state-machine representation, deterministic deadline capture and a serializable continuation for dynamic tasks.
- Loss: a wall-clock deadline may expire while the game is paused; on resume the wait may already be complete.
- Gain: elapsed real time remains consistent across game pause/resume.
- Loss: in-flight duration cannot be changed by updating the source variable.
- Gain: deadline remains deterministic and serializable.

## Required validation

Verify the Mlogly wall-clock provider advances during pause; measure double-valued deadline precision and ±1 tick observation, fractional deadlines, L1 duration rejection, L8 horizon warning, one static polling check per Processor Yield slice, dynamic timer queue dispatch, nested non-aliased wait slots and maximum practical horizon. Verify Processor Yield support for every target profile.

## Acceptance gate

Pin the supported Mindustry source/build, verify every wait boundary in live game, and approve measured accuracy/resource bounds before changing status to ACCEPTED.


## Closed duration and nested-wait rules

- The deadline is computed once on entry using double arithmetic.
- Language accuracy is ±1 processor tick (≈16.7 ms at 60 ticks/s).
- Negative, non-finite or not-provably-finite duration is rejected by L1 with `WAIT_DURATION_NOT_FINITE`; zero is immediate completion.
- L8 emits `WAIT_EXCEEDS_PRACTICAL_HORIZON` when the configured `maxPracticalWait` is exceeded.
- Nested wait sites each receive a dedicated stable frame slot; no cross-site aliasing/reuse is allowed.

These semantics are closed as a PROPOSED language decision. Runtime compatibility with the wall-clock @second contract remains a target implementation/validation requirement.
