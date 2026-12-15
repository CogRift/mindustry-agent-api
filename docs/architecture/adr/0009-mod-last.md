# ADR-0009: Mindustry editor mod is last

**Status: ACCEPTED.**

## Decision
The mod that modifies Mindustry's built-in editor and supplies final in-game integration is the last ROADMAP phase.

## Reason
Mlogly's VFS, task semantics, compiler and protocol must be stable before invasive editor integration is introduced.

## Alternatives
Start with the mod or use hardcoded command data as production truth.

## Cost/risk
Earlier phases need test fixtures or temporary providers. These must be labelled test-only and cannot claim live game validation.
