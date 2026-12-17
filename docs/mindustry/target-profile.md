# Mindustry target profile

**Status: PARTIALLY PINNED.** The project target is Mindustry v8 build 160.5. Runtime platform, mod build toolchain and CI execution details remain OPEN.

Update this file with immutable identifiers and evidence before the first game-side mod implementation PR. Do not fill fields from memory or from an unpinned upstream branch.

## Game target

| Field | Selected value | Evidence |
|---|---|---|
| Game release/version | **v8 Build 160.5** | [Official release v160.5](https://github.com/Anuken/Mindustry/releases/tag/v160.5) |
| Game build identifier | **160.5** | Official release asset set for tag `v160.5` |
| Mindustry source commit | `067c720a8817c1c9fb586c03898a7d948caaed56` | [Tag v160.5](https://github.com/Anuken/Mindustry/commit/067c720a8817c1c9fb586c03898a7d948caaed56) |
| Desktop game artifact | [Mindustry.jar](https://github.com/Anuken/Mindustry/releases/download/v160.5/Mindustry.jar) | Official v160.5 release asset; SHA-256 below |
| Desktop game artifact SHA-256 | `c2fd5a5dcb8d306525bb47ff28121237d4d25f53868562946491f2ef261dc272` | GitHub release asset digest (`Mindustry.jar`) |
| Runtime platform(s) | UNPINNED | supported OS/architecture |
| Headless server artifact | [server-release.jar](https://github.com/Anuken/Mindustry/releases/download/v160.5/server-release.jar) | Official v160.5 release asset; SHA-256 below |

Headless server artifact SHA-256: `0bd327c6c3d551e7e8fdab7b695517f809baacca3b1f5cb1c1a8dd74836620e0` (GitHub release asset digest, `server-release.jar`).

Headless launch command/prerequisites and CI execution mode remain OPEN and must be confirmed against the selected platform.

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

- The selected baseline is intentionally v8 build 160.5, even though later v160.x releases exist; do not silently float to a newer build.
- A game build, source commit, mod entry mechanism or runtime platform change requires an explicit profile update and rerun of affected integration tests.
- A build artifact is identified by immutable version/commit plus SHA-256; a branch name such as `master` is not sufficient.
- Test fixtures and cached command schemas carry the profile/schema identity that produced them and are visibly marked stale when identities differ.
- The profile may list multiple supported targets, but each row must have its own reproducible build and integration evidence.
