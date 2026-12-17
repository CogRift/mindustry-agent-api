# Mindustry target profile

**Status: OPEN / UNPINNED.** This is a required implementation input, not a statement that any particular Mindustry build or toolchain has been selected.

Update this file with immutable identifiers and evidence before the first game-side mod implementation PR. Do not fill fields from memory or from an unpinned upstream branch.

## Game target

| Field | Selected value | Evidence |
|---|---|---|
| Game release/version | UNPINNED | release/tag or runtime-reported value |
| Game build identifier | UNPINNED | exact build metadata |
| Mindustry source commit | UNPINNED | immutable commit SHA |
| Game artifact URL | UNPINNED | exact downloadable artifact |
| Game artifact SHA-256 | UNPINNED | locally verified digest |
| Runtime platform(s) | UNPINNED | supported OS/architecture |
| Headless/integration launch mode | UNPINNED | reproducible command and prerequisites |

## Mod build target

| Field | Selected value | Evidence |
|---|---|---|
| Mod entry point / packaging mechanism | UNPINNED | target-version source/API |
| JDK vendor and version | UNPINNED | CI and local toolchain |
| Build system and wrapper version | UNPINNED | committed wrapper/lock files |
| Mod dependency coordinates and versions | UNPINNED | dependency lock |
| Mod artifact naming/version scheme | UNPINNED | release/build metadata |

## Runtime and protocol identity

| Field | Selected value | Evidence |
|---|---|---|
| Initial mod version | UNPINNED | build metadata |
| Bootstrap/provider API version | UNPINNED | versioned contract |
| Command schema revision | UNPINNED | provider output |
| Processor profile revision | UNPINNED | live-game capability discovery |
| Supported processor kinds | UNPINNED | tested target profiles |
| Test world/map and deterministic seed | UNPINNED | integration test fixture |
| CI integration command | UNPINNED | workflow/job name and command |

## Change policy

- A game build, source commit, mod entry mechanism or runtime platform change requires an explicit profile update and rerun of affected integration tests.
- A build artifact is identified by immutable version/commit plus SHA-256; a branch name such as `master` is not sufficient.
- Test fixtures and cached command schemas carry the profile/schema identity that produced them and are visibly marked stale when identities differ.
- The profile may list multiple supported targets, but each row must have its own reproducible build and integration evidence.
