# PROPOSED: effects.join.table

**Status: PROPOSED.** This versioned table defines how block effects compose. It is data consumed by the IDE/compiler registry, not a switch statement hardcoded in compiler passes.

## 1. Schema identity

The table is versioned by `effectSchemaVersion`. Every block-family manifest carries both `blockManifestVersion` and `effectSchemaVersion`. A manifest requiring an unsupported effect schema is rejected; adding a new effect class requires an explicit effectSchemaVersion increment.

## 2. Effect classes

| Class | Semantics | Replay-safe | Default safePointAfter |
|---|---|---|---|
| `pure` | Does not read or write external state | Yes | `always` |
| `readOnly` | Reads external state but does not write it | Yes | `always` |
| `idempotentWrite` | Writes state; repeating the completed operation is safe | Yes | `always` |
| `nonIdempotentWrite` | Writes state; repeating may duplicate/change an externally visible result | No | `afterCommit` |
| `blocking` | May suspend or wait for another condition/state transition | Depends on the underlying operation | `afterCommit` |
| `throws` | May transfer control to an exception handler | Depends on effects before the throw | `never` inside a try region; `always` outside/after handler |

The six classes form the closed v1 taxonomy. A new class requires a new effectSchemaVersion. A block descriptor may declare one class; a composite IR operation carries a normalized `effectClasses[]` set so that orthogonal behavior is not lost.

## 3. Join algebra

`join(A, B) = normalize(A ∪ B)`.

Normalization rules:

1. `pure` is the identity element and is removed when any other class is present.
2. `nonIdempotentWrite` subsumes `idempotentWrite` for replay classification. If a composition contains both, the normalized write classification contains `nonIdempotentWrite`, not `idempotentWrite`.
3. `readOnly` is retained alongside write classes when the composition both reads external state and writes state.
4. `blocking` and `throws` are orthogonal control-flow traits. They remain alongside read/write classes; they do not erase or imply write behavior.
5. The normalized set is sorted by the canonical class order: pure, readOnly, idempotentWrite, nonIdempotentWrite, blocking, throws. This makes serialization deterministic.

Examples:

| A | B | join(A,B) |
|---|---|---|
| pure | pure | pure |
| pure | readOnly | readOnly |
| idempotentWrite | nonIdempotentWrite | nonIdempotentWrite |
| pure | blocking | blocking |
| readOnly | blocking | readOnly + blocking |
| idempotentWrite | blocking | idempotentWrite + blocking |
| nonIdempotentWrite | throws | nonIdempotentWrite + throws |
| throws | blocking | blocking + throws |

Replay safety is derived from the normalized descriptor plus operation-level replay policy: any `nonIdempotentWrite` makes automatic replay unsafe; `blocking` alone does not determine replay safety; `throws` alone does not make prior side effects replay-safe. If a command has additional constraints, its manifest must declare `replayPolicy = safe | unsafe | requiresCheckpoint`.

## 4. Block-family manifest

Every block family publishes a manifest in the IDE block registry. The compiler resolves a block descriptor from the registry; it does not hardcode concrete block IDs or their lowering behavior.

```yaml
blockFamily: "mlog.memory"
blockManifestVersion: 1
effectSchemaVersion: 1
blocks:
  - blockId: "mlog.memory.read"
    lowering: "read cell @addr -> @result"
    effectClass: "readOnly"
    safePointAfter: "always"
    serializable: true
  - blockId: "mlog.memory.write"
    lowering: "write @value @addr"
    effectClass: "nonIdempotentWrite"
    safePointAfter: "afterCommit"
    serializable: true
```

Each block descriptor includes, at minimum:

- `blockId`, `lowering` or stable `loweringId`;
- `inputTypes[]` and `outputTypes[]`;
- `effectClass` (or normalized `effectClasses[]` for a compound intrinsic);
- `safePointAfter`;
- `serializable` and serializer requirements;
- `requiredCapabilities[]`;
- `costModel` and any target-specific overrides;
- `replayPolicy` when it cannot be derived from the effect class alone.

The manifest is versioned and shipped with the IDE/block registry. Project files may pin the registry version/snapshot but do not copy or fork the implementation manifest unless a future extension contract explicitly permits it.

## 5. safePointAfter policy

Allowed values:

- `always`: a candidate safe point immediately after the block.
- `afterCommit`: a candidate only after the externally visible operation has completed/committed.
- `never`: no safe point may be inserted immediately after this block (for example inside an indivisible lowering region or protected try region).
- `conditional`: Yield Inserter decides using CFG, budget, liveness, serializer and exception-region analysis.

Default policy:

- `pure`, `readOnly`, `idempotentWrite` → `always`, unless inside an indivisible lowering group.
- `nonIdempotentWrite` → `afterCommit`.
- `blocking` → `afterCommit`; wait/yield operations have their own explicit safe-point lowering.
- `throws` → `never` inside try by default, `always` after the handler/region boundary.

The descriptor says where a safe point may be placed; it does not force the Yield Inserter to place one at every candidate. CFG reachability, liveness, effects, budget and `allowYieldInsideTry` remain mandatory constraints.

## 6. Composite effects

- Sequence: join the effects of all operations in execution order.
- Branch: join the effects of all branches conservatively.
- Loop: join body and condition effects; if the body contains `blocking`, a Processor Yield is mandatory on the loop backedge.
- Function call: effect set is the join of callee body effects; recursive call graphs use a fixed-point iteration until stable.
- Library function: transitive union of the exported implementation's effects; an asserted pure export must be verified against its implementation/registry contract.
- try/catch/finally: compose body and handler effects; default safe-point restrictions for protected regions still apply.

## 7. Consumer contracts

- L1 assigns primitive block effects and composes AST/function effects.
- Yield Inserter consumes `effectClasses[]`, `safePointAfter`, liveness and atomic-region metadata.
- Task Splitter consumes effect sets for safe boundaries and per-segment replay/cost policy.
- Runtime failover/reconciliation consumes `replayPolicy`; it never infers safety from a function name or UI category.

Required tests: join associativity/commutativity/idempotence; deterministic normalization; replay safety; safePointAfter behavior in sequences, branches, loops, recursive functions and try regions.
