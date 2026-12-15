# ADR-0004: Variable scopes and automatic type inference

**Status: ACCEPTED. Cross-cluster consistency OPEN.**

## Decision
super = whole system; global = one CodeSpace; local = one task instance. Infer types from assignments and block/function output contracts. No explicit ordinary variable type declarations. Object-valued path promotes the entire task to static.

## Reason
Matches implicit MLOG assignment style while providing enough information for shared-memory serialization and processor affinity.

## Alternatives
- Manual type annotations — rejected.
- Store all values processor-locally — rejected for super/global.
- Copy native Object into memory bank — rejected as unsafe/non-portable.

## Cost/risk
Concurrent shared writes need a defined protocol. Type unions may conservatively promote a task. Library type providers need explicit storage and serialization descriptors.
