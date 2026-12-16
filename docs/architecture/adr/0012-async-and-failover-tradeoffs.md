# ADR-0012: Async exception and standby-master trade-offs

**Status: PROPOSED. Not accepted and not implemented.**

## Context

Yield and failover affect control-flow integrity and duplicate side effects. These semantics must be explicit before Scheduler or worker recovery is implemented.

## Proposed decisions

### Yield inside try

Yield inside a try region is disabled by default (`allowYieldInsideTry=false`). A task may opt into alternate semantics only when the compiler/runtime contract guarantees that the exception region and handler continuation survive suspension and that exceptions are observed at a specified safe point.

- Cost: code inside the protected region cannot cooperatively yield by default.
- Benefit: a continuation cannot silently leave the active exception region and bypass its handler.

### Cold-standby master

A cold-standby master reserves a compatible processor slot and does not execute user task bodies while standby.

- Cost: one processor is unavailable for user-task throughput.
- Benefit: a preselected failover candidate can assume dispatch ownership after the prior master is fenced.
- Epoch increment alone is not fencing. Promotion requires verified disablement or authoritative proof that the old master is absent; otherwise dispatch remains frozen/degraded.

### Replay policy

Replay is permitted only where effects are replay-safe or a checkpoint establishes the last committed operation. pure/readOnly/idempotentWrite may be replay-safe under their descriptors; nonIdempotentWrite must not be retried after ambiguous completion without proof.

## Acceptance gate

Validate exception/cleanup behavior across suspension and cancellation, master fencing under lag/disconnect scenarios, stale worker message rejection, and no-duplicate execution for non-idempotent operations.
