# ADR-0003: Static/dynamic task semantics

**Status: ACCEPTED. Static clone capacity OPEN.**

## Decision
Static task is pinned, unsplittable and keeps context resident across Yield. Dynamic task saves/restores full context at each Yield and may split into sequential continuation segments. threadCount is independent instance count. Native Object use forces static.

## Reason
Dynamic context must be serializable through numeric shared memory. Native game Object references are bound to a concrete game/processor context and cannot safely be copied as raw memory values.

## Alternatives
- Split all tasks — rejected because static tasks cannot be moved/split.
- Treat segment count as threadCount — rejected because segments are sequential while task copies are independent.
- Serialize native Object — rejected because pointer/value serialization does not preserve live game object identity.

## Cost/risk
Dynamic incurs memory and dispatch overhead. Static consumes resident capacity and cannot load-balance by migration. Static clone semantics need validation on real processors.
