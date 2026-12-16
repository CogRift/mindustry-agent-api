# ADR-0010: Data-driven compiler graph and formal stage contracts

**Status: PROPOSED. Not accepted and not implemented.**

## Context

The earlier compiler pipeline description was an ordered list of actions. That is insufficient to implement independent passes, cache artifacts, inspect intermediate results or test stage invariants. The project must also record which pass composition/configuration produced a build without embedding compiler implementation code.

## Proposed decision

- The project stores its pass graph and per-project pass configuration under `/rtos/compiler/`.
- Pass implementation code and the static pass registry are supplied by the IDE; the project refers to a pass through stable `passId`.
- L0–L8 are versioned logical data-contract boundaries, even when multiple stages are hosted by one physical MVP pass.
- Each stage declares typed input/output artifacts, preconditions, postconditions, diagnostics and property tests.
- A stage is implementation-ready only when its invariants can be tested without inspecting implementation.
- Splitter and Scheduler implementation work is blocked on the formal contracts listed in architecture-readiness.md.

## Alternatives considered

- Keep only a hand-written ordered pipeline list: rejected as non-testable and insufficient for graph inspection.
- Embed pass implementation JavaScript in the project in MVP: rejected; user-authored modules are deferred to v2.
- Treat L0–L8 as mandatory separate processes: rejected; contracts are mandatory, process boundaries are not.
- Implement Splitter/Scheduler while contracts remain incomplete: rejected due to semantic drift and expensive rework.

## Cost and risk

The IDE must maintain registry compatibility and versioned artifact schemas. Project archives must be validated against their pass graph and registry version. Pipeline editing and migration become explicit work.

## Acceptance gate

Require graph-schema validation tests, per-stage property tests, deterministic cache/build tests and compatible port/type/version rules before moving this ADR to ACCEPTED.
