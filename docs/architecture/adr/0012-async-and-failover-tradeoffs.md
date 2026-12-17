# ADR-0012: Yield in exception regions and Master failover

**Status: ACCEPTED at the policy level. Runtime timing, quorum parameters and adversarial interleaving validation remain OPEN.**

## Context

Yield must not prevent exception handlers or cleanup from running. Master failover must not promote a standby solely because a heartbeat timed out, and the protocol must remain compatible with vanilla Mindustry.

## Decision: Yield inside try/catch/finally

- Yield is permitted at compiler-proven safe loop boundaries inside try/catch/finally regions.
- This is not a blanket prohibition on Yield inside try.
- The compiler must preserve active handler identity, pending exception, cleanup/finally position and continuation state using the execution-class storage model: processor-resident state for static Tasks, serialized dynamic context for dynamic Tasks.
- The safe point may not split an indivisible operation or leave a side effect half-committed.
- On cancellation/unwind, finally executes according to the language cleanup order; after finally, a pending exception is re-raised unless explicitly suppressed.
- A Yield at an arbitrary point inside a protected region is not implied; only the accepted loop-safe-point policy is allowed.

**Cost:** exception/control state increases context size and compiler analysis complexity.  
**Benefit:** long or polling loops inside protected regions remain cooperative.

## Decision: Lease + epoch + Worker quorum

- One active Master Kernel owns dispatch; a cold standby does not assign user work.
- The active Master renews a lease tied to a monotonically increasing master epoch and simulation-tick expiry.
- Worker quorum observes lease/heartbeat state. A standby may promote only after lease expiry and the required quorum confirms the former Master is no longer renewing the current lease.
- Promotion publishes a higher epoch. Workers reject assignments/results carrying an older epoch or invalid lease identity.
- If lease state or quorum is ambiguous, dispatch freezes; the standby does not promote.
- The design requires no external watchdog mod and no non-vanilla game modification.

**Safety boundary:** lease + epoch + quorum is protocol-level logical fencing only where every dispatch consumer and protected state/effect boundary validates the current token. A shared-memory lease cannot physically stop a stale processor from executing arbitrary unguarded MLOG writes. The implementation must not claim hard physical fencing or safety for writes that bypass validation.

**Recovery boundary:** losing a static Worker fails its bound Task Instance; the instance cannot be continued on another processor because its execution state was never serialized. An explicit restart is a fresh Task Instance with a new identity. Dynamic Task Instances may be restored only from a committed context after the former Worker has stopped writing, and only on a Worker bound to the same Task.

**Cost:** periodic lease traffic, quorum observation and possible fail-closed downtime.  
**Benefit:** vanilla-compatible, centralized dispatch ownership with stale-message rejection under the guarded-write protocol.

## Replay policy

Replay is permitted only where effects are replay-safe or a checkpoint establishes the last committed operation. `pure`, `readOnly` and `idempotentWrite` may be replay-safe under their descriptors. `nonIdempotentWrite` must not be retried after ambiguous completion without proof.

## Required validation

Validate exception/cleanup behavior across Yield and cancellation; conditional loop safe points; lease expiry/renewal under lag and pause; quorum disagreement; stale-master resume; rejection of stale Worker dispatches/results; and no duplicate execution of ambiguous non-idempotent operations.
