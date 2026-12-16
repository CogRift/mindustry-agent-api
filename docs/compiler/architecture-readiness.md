# PROPOSED: compiler architecture readiness and acceptance plan

**Status: PROPOSED.** This document records the readiness gate for implementation. It does not claim that compiler, RTOS or Agent API code exists.

## 1. Definition of ready

A stage is implementation-ready only when:
- its input artifact is explicitly typed and versioned;
- its output artifact is explicitly typed and versioned;
- preconditions, postconditions and invariants are written;
- diagnostics for invalid input are named and source-mapped;
- property/contract tests can verify the invariants without inspecting the implementation;
- dependent stage contracts agree on units, ownership, schema versions and failure behavior.

The practical test is: **can a property test be written for the stage invariant without looking at its implementation?** If not, the stage is not yet a formal contract.

Documentation volume is not the readiness criterion. A detailed narrative or ordered list of compiler actions is not a replacement for typed stage contracts.

## 2. Source-of-truth documents

| Document | Required role |
|---|---|
| `docs/compiler/ir/L0-L8.contracts.md` | Authoritative input/output/precondition/postcondition contract for L0–L8 |
| `docs/compiler/ir/invariants.md` | Cross-stage invariants and required property tests |
| `docs/compiler/proposed-contracts.md` | Project pipeline graph, Block Environment, async lowering, frame, Yield Inserter, effects, Task Splitter and runtime proposals |
| `docs/compiler/pipeline.md` | Narrative overview and navigation only; not a normative ordered-action source |
| `docs/runtime/task-model.md` | Static/dynamic task semantics plus runtime lifecycle integration references |
| `docs/blocks/base-blocks-and-libraries.md` | Block-to-lowering/effects/safe-point map |
| `docs/rtos/kernel-contract.md` | Master/worker ownership, timer queue, telemetry and reconciliation |
| `docs/architecture/adr/0010-compiler-pipeline-contracts.md` | Pipeline/pass/IR architecture trade-offs |
| `docs/architecture/adr/0011-wait-clock-and-lowering.md` | wait clock, polling and no-WaitI trade-offs |
| `docs/architecture/adr/0012-async-and-failover-tradeoffs.md` | yield-in-try and standby-master trade-offs |

The old coarse `pipeline.md` remains as an introduction and links to the normative contracts. It is not the source of truth for stage semantics.

## 3. Explicit trade-offs

| Decision | Cost / what is lost | Benefit / what is gained |
|---|---|---|
| All Mlogly timed wait lowers to @second polling; native timed WaitI is not used | Static tasks require a Processor Yield on every poll backedge; dynamic tasks store the deadline in the timer queue | One explicit serializable wait model for every task class |
| Mlogly @second is a double wall-clock source with tick-granularity observation and advances during game pause | A conforming provider/adapter is required; stock upstream Mindustry @second does not itself satisfy the pause behavior | Deadline semantics stay stable and do not depend on pause state |
| waitSeconds is captured once on entry | An in-flight wait cannot have its duration changed by mutating the source variable | Deterministic deadline and serializable continuation |
| Yield inside try is disabled by default | A task cannot cooperatively yield inside that protected region unless opt-in alternate semantics are specified | Default control-flow and exception-region behavior remains explicit |
| A cold-standby master reserves a processor | One processor is not available for user-task throughput while on standby | Recovery path exists after loss of the active master |
| Native WaitI is never emitted | A separate target Processor Yield primitive is required | No hidden timed-wait state and uniform explicit suspension semantics |

The language contract is now explicitly wall-clock: @second is a monotonic double and continues during game pause. This differs from current stock upstream Mindustry, where GlobalVars derives @second from state.tick / 60f and Logic.update does not advance state.tick while paused. A compatible Mlogly target must provide a clock override/adapter and advertise the capability; without it the target is incompatible. The host implementation is not assumed to exist merely because the contract is documented.


## 4. wait clock and polling contract

- `waitUntilPollSeconds` is a positive finite fractional-seconds value. The field `waitUntilPollTicks` is removed.
- `@second` in the Mlogly language contract is a monotonic double wall-clock and continues while game simulation is paused.
- Current stock Mindustry does not meet that contract: upstream `GlobalVars.update()` derives `@second` from `state.tick / 60f`; `Logic.update()` advances `state.tick` only when not paused. Therefore the Agent/target integration must override the source exposed to Mlogly `@second` with a monotonic wall-clock value and advertise `clock.second.monotonic-wall`.
- A target profile without the capability is incompatible; the compiler/deployer must not silently fall back to simulation time.
- `wait(duration)` captures `deadline = @second + duration` once. Comparison is double floating-point `@second < deadline`.
- L1 requires duration to be numeric, provably finite and nonnegative. Any violation uses `WAIT_DURATION_NOT_FINITE`; zero is immediate completion.
- L8 warns `WAIT_EXCEEDS_PRACTICAL_HORIZON` when duration exceeds `maxPracticalWait` in `compiler.conf`.
- Nested wait sites have distinct frame slots; no cross-site slot reuse.
- Contract accuracy is ±1 processor tick (≈16.7 ms at 60 ticks/s) on compatible target profiles. During pause the clock advances; if processor execution is also suspended, completion is observed at the first processor slice after resume.
- These decisions remain PROPOSED until target host clock and per-processor timing are verified on the supported Mindustry builds.

## 5. Live-game specification validation

These checks are part of specification acceptance, not optional post-implementation tuning.

| Check | Target | Required evidence |
|---|---|---|
| @counter observability | Micro, Logic and Hyper processors | Readability, reset/wrap behavior and sampled delta under known control-flow |
| @counter-delta interpretation | All supported processor profiles | Demonstrate it is only a progress signal; test jumps, loops, stalls and yields |
| Throughput calibration | Different world loads: units, explosions, draw and ordinary updates | Calibration coefficient distributions, drift and error bounds |
| T_master_lost | Active/standby master | False-positive/false-negative rates under tick stalls, pause, lag and disconnect |
| Static resident capacity | Every processor profile | Maximum placeable instance count after full image, RTOS/dispatch and resident-state overhead |
| Dispatch race safety | Several workers, full inboxes and delayed/stale messages | Confirm single-writer dispatch and mailbox ownership; do not reintroduce a multi-worker CAS-less claim |
| Static polling cost | Short/long wait, each @ipt profile | Exactly one Processor Yield per polling backedge, one check per execution slice, measured instruction cost |
| Dynamic timer wait | Different deadlines and scheduler loads | No spin-dispatch before deadline; correct first dispatch at/after deadline |
| @second precision | Boundary waits, fractional durations, long sessions, pause/resume | Double source; contract ±1 tick; prove the provider continues while paused and measure overshoot |
| Wait edge cases | Negative, zero, NaN, +Infinity, huge finite, nested waits | negative/NaN/Infinity/not-provably-finite rejection, zero completion, horizon warning and nested-slot correctness |

## 6. Resource accounting rule

Three quantities must remain separate:

1. **Program-size limit:** maximum number of instructions in a loaded MLOG image.
2. **Per-tick execution throughput:** instructions executable in one simulation update, based on processor `@ipt` and processor behavior.
3. **RTOS overhead:** dispatch, save/restore, mailbox and scheduler work, which consumes generated program size and/or runtime throughput according to the actual emitted code.

A static polling wait is a short MLOG image. Yield Inserter must place Processor Yield on the polling backedge so each execution slice performs one check and returns to the processor scheduler; it does not save a frame or invoke RTOS dispatch. A dynamic timer wait additionally saves its state, enters WAITING_TIMER and is not dispatched until its deadline is reached. The Splitter must not model polling's repeated runtime execution as extra generated image length; it must account for it as throughput/utilization cost.

## 7. Anti-patterns

- Do not begin Task Splitter before costs distinguish program size from throughput and before safe points are defined.
- Do not begin Scheduler before the single-writer dispatch/mailbox and timer-queue contracts are defined.
- Do not introduce temporary IR structures without a typed boundary and migration/version policy.
- Do not hardcode commands, costs or effects in compiler passes; use the versioned command registry.
- Never emit native `WaitI`, including as Processor Yield. Processor Yield must use its own declared target/mod capability `processor.yield`; targets without it are incompatible, and no `wait 0`/native WaitI fallback is allowed.
- Do not convert an Object-bearing static task into dynamic merely because no resident slot is available.
- Do not treat version checking as CAS or claim atomicity in MLOG shared memory.
- Do not call @counter-delta an exact executed-instruction counter or CPU utilization.
- Do not assume the stock Mindustry built-in @second implements Mlogly wall-clock semantics: upstream currently derives it from state.tick and pauses it with simulation. A target provider must explicitly conform.
- Do not let a cyclic jump stand in for Processor Yield; the yield operation must be present in the generated IR/backend.

## 8. Required scope of the next architecture PR

The next architecture PR must contain the following contract work before implementation PRs for Task Splitter or Scheduler:

1. Formal IR L1–L4: types, invariants, source mapping, deterministic names and transition rules.
2. Async lowering: wait polling with verified @second float/clock semantics; yield, spawn, join, try/catch/finally and cancel canonical forms.
3. Context model: frame layout, liveness, schema version, resumeContinuationId, call stack and exception state.
4. Yield Inserter: safe-point analysis, mandatory points, budget control and fairness.
5. Effects classes: pure, readOnly, idempotentWrite, nonIdempotentWrite, blocking and throws, with mappings from command registry.
6. Pipeline graph contract: pipeline.graph.json, pass registry, typed ports, graph validation and deterministic order.

Only after this contract PR is merged should implementation PRs for Task Splitter and Scheduler be opened. That order is a dependency constraint, not a claim that the PR itself implements either component.

## 9. Acceptance status

The language-level wait contract is resolved but remains PROPOSED until the overall architecture is accepted. Frame schema, effect manifests and Agent API wire format are now specified as PROPOSED contracts. Target clock-provider conformance and real-game validation remain required; no entry is ACCEPTED by this PR.
