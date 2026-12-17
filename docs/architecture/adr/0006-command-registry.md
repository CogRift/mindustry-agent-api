# ADR-0006: Game-sourced command registry

**Status: ACCEPTED.**

## Decision
Active game/mod supplies commands, argument schemas, allowed values, processor capabilities and live validation. Cache is versioned by game/mod/API/schema/profile. It is never production source of truth.

## Reason
Embedded tables inevitably drift when game or mods change commands, values or semantic constraints.

## Alternatives
- Hardcoded IDE table — rejected.
- Wiki as runtime validator — rejected.
- Compile-only validation — insufficient for world/context-dependent rules.

## Cost/risk
Live discovery is supplied incrementally by the base game-side provider core introduced in Phase 1; modification of the built-in Logic Editor remains the final integration phase. Offline editing may use a stale/unverified cache, which cannot certify deployment.
