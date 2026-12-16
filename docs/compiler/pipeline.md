# Compiler pipeline overview

**Status: PROPOSED.** This page is a narrative introduction and navigation entry point. It is not the normative source for stage behavior, data structures or compiler action ordering.

Mlogly uses a project-configured, data-driven pass graph. The project stores the graph and per-pass configuration under `/rtos/compiler/`; pass implementations and the registry are provided by the IDE. Formal stage boundaries are L0–L8.

## Normative contracts

- [L0–L8 stage contracts](ir/L0-L8.contracts.md) — typed input/output artifacts, preconditions, postconditions and per-stage checks.
- [Cross-stage invariants](ir/invariants.md) — source mapping, determinism, effects, CFG, continuation, wait, safe-point and graph invariants.
- [Proposed compiler/runtime contracts](proposed-contracts.md) — project pipeline graph, Block Environment, async lowering, dynamic Task Instance context frame, static Task data allocation, execution-class-specific Yield Inserter, Task Splitter, execution manifest, runtime and Agent API.
- [Architecture readiness and acceptance plan](architecture-readiness.md) — readiness gate, trade-offs, live-game validation, anti-patterns and implementation-readiness gates.

## Logical stage map

| Level | Stage | Main boundary |
|---|---|---|
| L0 | Frontend | Blockly MIPS/MLOG text + Block Environment → source-mapped AST |
| L1 | Semantic | AST + command/library descriptors → TypedModel with symbols, types and effects |
| L2 | HIR | TypedModel → explicit CFG and HIR |
| L3 | Async lowering | HIR → StateMachineIR |
| L4 | Scheduling | StateMachineIR → ContinuationIR with frame and safe points |
| L5 | Processor lowering | ContinuationIR → target-specific ProcessorIR |
| L6 | RTOS generation | ProcessorIR + kernel contract → ModuleSet |
| L7 | Backend | ModuleSet → MLOG images, continuation tables and source maps |
| L8 | Verify | Images + metadata → VerifiedBundle or source-mapped diagnostics |

L0+L1 and L5+L6+L7 may be hosted by combined MVP passes, but their artifact contracts remain independently observable and testable.

## Build outputs

Intermediate artifacts remain under `build/`; `build/execution-threads.json` describes Tasks, requested/allocated Workers, Task Instances, segment chains and Master-published assignments. `out/` contains final MLOG images only.

Compiler correctness is established by stage invariants and their contract/property tests, not by the presence of a long ordered checklist.
