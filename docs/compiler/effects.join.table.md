# PROPOSED: effects join table (human-readable explanation)

**Status: PROPOSED.** The machine-readable source of truth is [effects.join.table.json](effects.join.table.json). This document explains the v1 effect and safe-point rules consumed by IDE/compiler registries.

## 1. Closed v1 taxonomy

| Effect | Semantics | Replay-safe | Default safePointAfter |
|---|---|---|---|
| `pure` | Does not read/write external state | Yes | `always` |
| `readOnly` | Reads external state, does not write | Yes | `always` |
| `idempotentWrite` | Writes state; repeating a committed operation is safe | Yes | `always` |
| `nonIdempotentWrite` | Writes state; repeating may duplicate/change externally visible outcome | No | `afterCommit` |
| `blocking` | May suspend/wait for another state transition | Inherits underlying state effect | `afterCommit` |
| `throws` | May transfer control to an exception handler | Does not grant replay safety by itself | `never` inside active try; after handler outside |

The six classes form the closed v1 taxonomy. Adding a class or changing an existing class's semantics requires an `effectSchemaVersion` increment. A block-family manifest carries both `blockManifestVersion` and `effectSchemaVersion`; an unsupported/incompatible schema is rejected, never guessed.

## 2. State-effect ordering and modifiers

The state-effect order is:

`pure < readOnly < idempotentWrite < nonIdempotentWrite`.

`blocking` and `throws` are orthogonal control-flow modifiers. They remain attached to the resulting state effect and do not erase or imply a write effect. `pure` is the identity state effect and is omitted when a stronger state effect exists.

## 3. Join algebra

For two effect sets:

`join(A, B) = normalize(A ∪ B)`.

Normalization:

1. Select the highest-ranked state effect.
2. `nonIdempotentWrite` subsumes `idempotentWrite`, `readOnly` and `pure`.
3. `idempotentWrite` subsumes `readOnly` and `pure`.
4. `readOnly` subsumes `pure`.
5. Preserve `blocking` and `throws` independently as modifiers.
6. Serialize normalized effect sets in the canonical order declared by `effects.join.table.json`.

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

Replay safety is derived from the normalized descriptor and optional operation-level `replayPolicy = safe | unsafe | requiresCheckpoint`. `blocking` alone does not determine replay safety; `throws` does not make earlier side effects replay-safe.

## 4. Block-family manifest

Each IDE block family publishes a manifest in the IDE block registry. The compiler resolves concrete block descriptors from this registry; compiler passes do not hardcode block IDs.

```yaml
blockFamily: "mlog.memory"
blockManifestVersion: 1
effectSchemaVersion: 1
blocks:
  - blockId: "mlog.memory.read"
    loweringId: "mlog.memory.read.v1"
    inputTypes: ["number"]
    outputTypes: ["number"]
    effectClass: "readOnly"
    safePointAfter: "always"
    serializable: true
    requiredCapabilities: ["memory.cell.read"]
    costModel: { instructionEstimate: 1 }
  - blockId: "mlog.memory.write"
    loweringId: "mlog.memory.write.v1"
    inputTypes: ["number", "number"]
    outputTypes: []
    effectClass: "nonIdempotentWrite"
    safePointAfter: "afterCommit"
    serializable: true
    requiredCapabilities: ["memory.cell.write"]
    costModel: { instructionEstimate: 1 }
```

Each descriptor includes, at minimum: blockId, loweringId/descriptor, input/output types, effectClass or effectClasses[], safePointAfter, serializability and serializer requirements, requiredCapabilities[], costModel, and replayPolicy when not derivable from effects alone. The manifest may also declare indivisible lowering-group identity.

## 5. safePointAfter policy

Allowed values:

- `always`: insert Processor Yield immediately after the block if the boundary is not inside an indivisible lowering group.
- `afterCommit`: insert only after the externally visible effect has completed and its commit/acknowledgement point is reached.
- `never`: no safe point immediately after this block; keep it inside its declared indivisible region.
- `conditional`: Yield Inserter decides using CFG, budget, liveness, serializer and exception-region analysis.

Defaults:

- `pure`, `readOnly`, `idempotentWrite` → `always`, unless in an indivisible group.
- `nonIdempotentWrite` → `afterCommit`.
- `blocking` → `afterCommit`; wait/yield have their own explicit suspension/safe-point lowering.
- `throws` → `never` inside active try, and only after handler/failure transition outside try.

The manifest describes candidate legal boundaries. It does not override CFG/liveness/effect-order/try-region proof. In particular, every potentially unbounded loop and every compiler-generated timed/condition wait polling backedge has a mandatory Processor Yield even if the body blocks themselves are pure.

## 6. Composition of larger constructs

- Sequence: join effects of all operations in execution order.
- Branch: join effects of all reachable branches conservatively.
- Loop: join body and condition; a blocking loop has a Processor Yield on each required backedge.
- Function call: transitive join of callee body effects; recursive call graph uses fixed-point iteration until stable.
- Library function: transitive join of exported implementation effects; a claimed pure export must be validated against its implementation contract.
- try/catch/finally: compose body and handlers; protected-region safe-point restrictions remain in force.

## 7. Consumers and required tests

- L1 maps primitive manifest effects and composes AST/function effects.
- Yield Inserter consumes `effectClasses[]`, `safePointAfter`, liveness, atomic-region and exception-region metadata.
- Task Splitter consumes effects for safe boundaries and per-segment replay/cost policy.
- Runtime failover/reconciliation consumes `replayPolicy`; it never infers safety from operation names or UI categories.

Required tests: join associativity/commutativity/idempotence; deterministic normalization; manifest schema compatibility; replay-safety derivation; safePointAfter behavior across sequences, branches, loops, recursive functions and try regions.
