# PROPOSED: effects join table (human-readable explanation)

**Status: PROPOSED.** The machine-readable source of truth is [effects.join.table.json](effects.join.table.json). This document explains its v1 composition rules.

## 1. Closed v1 taxonomy

| Effect | Meaning | Replay safety |
|---|---|---|
| `pure` | No external reads or writes | Yes |
| `readOnly` | Reads external state but does not write | Yes |
| `idempotentWrite` | Writes state; repeating the completed operation is safe | Yes |
| `nonIdempotentWrite` | Writes state; repeating may duplicate/change an externally visible result | No |
| `blocking` | May suspend/wait | Inherits underlying state effect |
| `throws` | May transfer control to an exception handler | Does not itself grant replay safety |

The first four are ordered state-effect classes:

`pure < readOnly < idempotentWrite < nonIdempotentWrite`.

`blocking` and `throws` are orthogonal modifiers.

## 2. Join

For a composite operation:
- State effect is the maximum rank in the state-effect order.
- Orthogonal modifiers are combined by set union.
- `pure` is the identity state effect and is omitted when a stronger state effect exists.
- `idempotentWrite` subsumes `readOnly`; `nonIdempotentWrite` subsumes `idempotentWrite`, `readOnly` and `pure`.
- `blocking` and `throws` are retained independently.

Examples:
| A | B | Result |
|---|---|---|
| pure | blocking | blocking |
| readOnly | blocking | readOnly + blocking |
| idempotentWrite | nonIdempotentWrite | nonIdempotentWrite |
| nonIdempotentWrite | throws | nonIdempotentWrite + throws |

Replay safety is not inferred from `blocking` or `throws`; it inherits the state effect and optional operation-level replay policy.

## 3. Block-family manifest

Every block family publishes a manifest in the IDE registry with `blockManifestVersion` and `effectSchemaVersion`. Each entry declares blockId, lowering descriptor/ID, input/output types, effectClass, safePointAfter, serializability, serializer requirements, target capabilities, costModel and optional replayPolicy. The compiler resolves these descriptors; it does not hardcode concrete block IDs.

## 4. Safe-point policy

- `always`: a candidate safe point immediately after the operation.
- `afterCommit`: only after the externally visible operation has completed/committed.
- `never`: no safe point immediately after this block, such as inside an indivisible/protected region.
- `conditional`: Yield Inserter decides using CFG, budget, liveness, serializer and exception-region analysis.

Defaults: pure/readOnly/idempotentWrite → always (unless inside an indivisible group); nonIdempotentWrite → afterCommit; blocking → afterCommit; throws → never inside an active try-region, and always after the handler/region boundary.

The descriptor says where a safe point may be placed, not that Yield Inserter must place one without CFG/liveness proof.
