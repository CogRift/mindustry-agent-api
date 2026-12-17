# ADR-0009: Built-in Logic Editor modification is the final integration phase

**Status: ACCEPTED.**

## Decision
Only modification/embedding of Mindustry's built-in Logic Editor and its final in-game UI integration belong to the last ROADMAP phase.

The base game-side mod/provider core and its automated test harness start in Phase 1. They expose the versioned game/provider boundary without patching or replacing the built-in editor. The late-phase editor integration consumes those already-tested contracts.

## Reason
Mlogly's VFS, task semantics, compiler and protocol must be stable before invasive editor integration is introduced. Deferring the editor patch does not defer the minimal game-side provider needed to test real game behavior from the beginning.

## Alternatives
- Starting with invasive editor modification was rejected because it couples the game UI to unfinished compiler/runtime contracts.
- Deferring all game-side code until the final phase was rejected because it would leave earlier phases dependent on fixtures and unverified assumptions.
- Hardcoded command data as production truth is rejected.

## Cost/risk
The early provider core and late editor bridge must share versioned contracts. Earlier compiler phases may use fixtures only until the live provider exposes the required schema; fixtures must be labelled test-only and cannot claim live game validation.
