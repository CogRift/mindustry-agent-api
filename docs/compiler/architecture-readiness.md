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
| `docs/runtime/task-model.md` | Task / Task Instance / Worker cardinality, context save/restore and runtime lifecycle integration |
| `docs/blocks/base-blocks-and-libraries.md` | Block-to-lowering/effects/safe-point map |
| `docs/rtos/kernel-contract.md` | Master-controlled Worker assignment, mailbox/context ownership, lease and telemetry |
| `docs/architecture/adr/0010-compiler-pipeline-contracts.md` | Pipeline/pass/IR architecture trade-offs |
| `docs/architecture/adr/0011-wait-clock-and-lowering.md` | wait clock, polling and no-WaitI trade-offs |
| `docs/architecture/adr/0012-async-and-failover-tradeoffs.md` | loop-safe Yield in try/finally and lease/epoch/quorum failover policy |
| `docs/architecture/adr/0016-task-instance-worker-context.md` | accepted Task / Task Instance / Worker cardinality, Master assignment and context switching |

The old coarse `pipeline.md` remains as an introduction and links to the normative contracts. It is not the source of truth for stage semantics.

## 3. Explicit trade-offs

| Decision | Cost / what is lost | Benefit / what is gained |
|---|---|---|
| `threadCount` is Worker count, but static/dynamic allocation differs | Static copy consumes one dedicated Worker; dynamic instances may multiplex only within their Task's Worker pool | Static isolation and dynamic throughput are explicit; no Worker executes an unrelated Task |
| Master Kernel assigns Workers | Master owns all dispatch policy and can become a bottleneck | No unsafe multi-worker claim protocol; one authority for lifecycle and assignment |
| Dynamic Yield persists compiler-derived modified-variable write sets; static Yield retains resident state | Dynamic may-write sets can conservatively write values that were not changed on a particular runtime branch; static copies consume dedicated Workers | Dynamic context survives switching; static execution never depends on a frame save |
| Static Task memory is separate from dynamic context frames | Fixed arrays require allocation metadata, bounds checks and lifetime management | Static execution can use arrays without serializing its processor-resident context |
| Vanilla MLOG dispatcher implements Yield | Dispatcher, context save and mailbox code consume instruction/throughput budgets | No mod-provided Yield opcode or required gameplay modification |
| `@second` is simulation time | Waits pause with game pause | Wait semantics work with unmodified vanilla simulation clock |
| `wait until` uses versioned snapshots and re-evaluates effectful conditions | Snapshot publication consumes memory; effectful polling repeats observable effects | Consistent reads and explicit observable condition semantics |
| Yield inside try/catch/finally is allowed at loop-safe points | Exception/cleanup state increases frame and compiler complexity | Long loops inside protected regions remain cooperative |
| Lease + epoch + Worker quorum governs Master promotion | Quorum disagreement can freeze dispatch; shared memory cannot physically stop unguarded stale writes | Vanilla-compatible logical fencing without external watchdog mods |
| Partial Worker allocation is default; `no-auto` prevents silent scale-up | Capacity may remain unused until explicit reallocation | Deployed Worker topology remains stable and predictable |

## 4. wait clock and polling contract

- `@second` is double-valued simulation time and pauses when the game is paused.
- `wait(duration)` captures `deadline = @second + duration` once; deadline comparison uses `@second < deadline`.
- L1 rejects negative/non-finite/not-provably-finite durations with `WAIT_DURATION_NOT_FINITE`; zero is immediate. L8 warns above `maxPracticalWait`.
- Accuracy is ±1 simulation tick (nominally ≈16.7 ms at 60 ticks/s).
- Both static and dynamic wait loops reach a vanilla-MLOG safe-point/Yield path; only dynamic saves a context frame and returns to a multiplexing dispatcher. Static resumes the same dedicated instance with processor-resident state.
- `wait until` uses versioned snapshots. Effectful conditions run again on every poll; results are not cached.
- Poll period precedence: per-pass config → project `compiler.conf` → built-in default; default one simulation tick.
- Long-wait diagnostics measure both per-iteration cost and total expected `@ipt` consumption.

## 5. Live-game specification validation

These checks are part of specification acceptance, not optional post-implementation tuning.

| Check | Target | Required evidence |
|---|---|---|
| @counter observability | Micro, Logic and Hyper processors | Readability, reset/wrap behavior and sampled delta under known control-flow |
| @counter-delta interpretation | All supported processor profiles | Demonstrate it is only a progress signal; test jumps, loops, stalls and yields |
| Throughput calibration | Different world loads: units, explosions, draw and ordinary updates | Calibration coefficient distributions, drift and error bounds |
| T_master_lost | Active/standby master | False-positive/false-negative rates under tick stalls, pause, lag and disconnect |
| Static Worker exclusivity | Each supported processor profile | No static Worker is reused for another Task/instance; one static copy per dedicated Worker |
| Dispatch race safety | Several workers, full inboxes and delayed/stale messages | Confirm single-writer dispatch and mailbox ownership; do not reintroduce a multi-worker CAS-less claim |
| Wait/dispatcher cost | Short/long wait, each @ipt profile | Static resident-state safe point cost vs dynamic save-set/outbox/dispatcher/reload cost |
| Dynamic timer wait | Different deadlines and scheduler loads | No spin-dispatch before deadline; correct first dispatch at/after deadline |
| @second simulation clock | Boundary waits, fractional durations, pause/resume | Verify no tick progression while paused and ±1 simulation tick observation |
| Wait edge cases | Negative, zero, NaN, +Infinity, huge finite, nested waits | negative/NaN/Infinity/not-provably-finite rejection, zero completion, horizon warning and nested-slot correctness |

## 6. Resource accounting rule

Three quantities must remain separate:

1. **Program-size limit:** maximum number of instructions in a loaded MLOG image.
2. **Per-tick execution throughput:** instructions executable in one simulation update, based on processor `@ipt` and processor behavior.
3. **RTOS overhead:** dispatch, save/restore, mailbox and scheduler work, which consumes generated program size and/or runtime throughput according to the actual emitted code.

Both static and dynamic polling waits execute a bounded check and yield through ordinary MLOG control flow. Static polling retains its processor-resident state and returns to the same dedicated Task Instance; it does not save a context frame or switch to another instance. Dynamic polling persists its compiler-derived modified-variable write set, publishes the Worker result and returns to the dispatcher, where the Master may schedule another instance of the same Task. The cost model separately accounts for image size, static Task memory access, dynamic save/restore, mailbox/dispatcher instructions and polling frequency.

## 7. Anti-patterns

- Do not begin Task Splitter before costs distinguish program size from throughput and before safe points are defined.
- Do not begin Scheduler before the single-writer dispatch/mailbox and timer-queue contracts are defined.
- Do not introduce temporary IR structures without a typed boundary and migration/version policy.
- Do not hardcode commands, costs or effects in compiler passes; use the versioned command registry.
- Never emit native `WaitI` or require a mod-provided Processor Yield capability. Dynamic Yield uses the compiler-generated context-save/outbox/dispatcher sequence in vanilla MLOG; static safe points preserve resident execution state and continue the same dedicated instance without a frame save.
- Do not convert an Object-bearing static task into dynamic merely because no dedicated Worker is available.
- Never multiplex a static Worker across Task Instances or unrelated Tasks.
- Do not serialize static execution context at Yield; fixed-size static arrays use Task-owned data memory, not continuation frames.
- Do not treat version checking as CAS or claim atomicity in MLOG shared memory.
- Do not call @counter-delta an exact executed-instruction counter or CPU utilization.
- Do not assume `@second` advances during pause; its accepted Mlogly contract is simulation-time and pauses with vanilla game simulation.
- Do not treat a cyclic jump alone as Yield. A dynamic Yield must persist its compile-time may-write set/control state, publish the Worker result and transfer to the dispatcher; a static safe point must preserve resident execution state and continue the same dedicated instance without a frame save or instance switch.

## 8. Remaining subsystem acceptance gates

The architecture decisions are recorded in ADR-0016 and the corresponding accepted policy entries in ADR-0011/0012. These gates do **not** block Phase 1 or other independent foundational work: the base game-side mod/provider core, its test harness, and Project/VFS work are explicitly intended to start first. The list below governs when the dependent compiler/RTOS subsystems may be treated as implementation-ready and when their guarantees may be claimed as validated:

1. Formal IR L1–L4: types, invariants, source mapping, deterministic names and transition rules.
2. Async lowering: simulation-clock wait polling, dispatcher Yield, spawn/join, loop-safe Yield inside try/catch/finally and cancel/unwind behavior.
3. Task Instance context: persistent frame layout, compile-time may-write set, separate restore/read set, schema version, continuation table and exception/control state.
4. Yield Inserter: safe-point analysis, mandatory points, budget control, Worker mailbox handoff and fairness for both execution classes.
5. Worker allocation: threadCount-to-Worker mapping, static one-instance-per-Worker exclusivity, dynamic same-Task multiplexing, partial/all-or-nothing behavior and no-auto scale-up.
6. Master/Worker runtime: single-writer assignments, mailbox sequencing and fail-closed recovery under the accepted lease/epoch/quorum policy.
7. Static Task data allocator: fixed-array layout, ownership, bounds and lifetime, kept separate from dynamic frames.
8. The exact Worker-group topology for split dynamic Tasks and target-specific lease/renewal/quorum parameters are explicitly deferred to the final two roadmap items; they are not prerequisites for starting the earlier implementation layers.

Implementation readiness is not implied by accepted architecture wording alone. Each gate requires executable property/contract tests and pinned-game validation where it depends on target behavior. Exact Worker-group topology and lease/renewal/quorum parameters remain deferred to the final two ROADMAP items; they are not prerequisites for Phase 1 or for implementation of independent earlier layers.

## 9. Acceptance status

Task / Task Instance / Worker semantics, Master assignment, simulation-clock wait semantics and vanilla dispatcher Yield are ACCEPTED at the architecture-policy level. Compiler/RTOS generation, frame schema, effect manifests and Agent API wire format remain PROPOSED until their implementation-readiness and target-validation gates pass. This repository remains documentation-only; no implementation is implied.
