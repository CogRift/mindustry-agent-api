# Mindustry target profile

**Status: IMPLEMENTATION TARGET PINNED.** The project target is Mindustry v8 build 160.5, Native desktop on Arch Linux, Java 17 bytecode and Gradle Wrapper 9.3.1. CPU architecture, local JDK vendor/patch level and the user's actual native smoke-test result remain OPEN.

Update this file with immutable identifiers and evidence before the first game-side mod implementation PR. Do not fill fields from memory or from an unpinned upstream branch.

## Game target

| Field | Selected value | Evidence |
|---|---|---|
| Game release/version | **v8 Build 160.5** | [Official release v160.5](https://github.com/Anuken/Mindustry/releases/tag/v160.5) |
| Game build identifier | **160.5** | Official release asset set for tag `v160.5` |
| Mindustry source commit | `067c720a8817c1c9fb586c03898a7d948caaed56` | [Tag v160.5](https://github.com/Anuken/Mindustry/commit/067c720a8817c1c9fb586c03898a7d948caaed56) |
| Desktop game artifact | [Mindustry.jar](https://github.com/Anuken/Mindustry/releases/download/v160.5/Mindustry.jar) | Official v160.5 release asset; SHA-256 below |
| Desktop game artifact SHA-256 | `c2fd5a5dcb8d306525bb47ff28121237d4d25f53868562946491f2ef261dc272` | GitHub release asset digest (`Mindustry.jar`) |
| Runtime platform(s) | **Native desktop on Arch Linux**; CPU architecture not yet pinned | User-selected deployment target |
| Headless server artifact | [server-release.jar](https://github.com/Anuken/Mindustry/releases/download/v160.5/server-release.jar) | Official v160.5 release asset; SHA-256 below |

Headless server artifact SHA-256: `0bd327c6c3d551e7e8fdab7b695517f809baacca3b1f5cb1c1a8dd74836620e0` (GitHub release asset digest, `server-release.jar`).

Headless launch: `java -jar server-release.jar` from an isolated working directory; the server loads Java mods from that directory's `config/mods/`. The provider smoke test uses this release artifact without modifying the built-in Logic Editor. Native Arch execution is the deployment target; GitHub Actions uses a Linux CI runner for repeatable automated smoke tests.

## Mod build target

| Field | Selected value | Evidence |
|---|---|---|
| Mod entry point / packaging mechanism | Java JAR + root `mod.hjson`; main class extends `mindustry.mod.Mod` | Mindustry v160.5 `Mod.java`, `Mods.ModMeta`, and server loader |
| JDK vendor and version | JDK 17 or newer; output bytecode is Java 17 (`--release 17`) | Gradle can run on JDK 17+; CI pins Temurin 17; native Arch may use JDK 21+ |
| Build system and wrapper version | Gradle Wrapper 9.3.1 | Mindustry v160.5 `gradle-wrapper.properties`; wrapper distribution checksum pinned |
| Mod API dependency | Official v160.5 `Mindustry.jar`, downloaded at build time and SHA-256 verified | Pinned release asset; not bundled into the mod JAR |
| Mod artifact naming/version scheme | `mlogly-agent-0.1.0.jar` | Gradle `jar` task + `mod.hjson` version |

## Runtime and protocol identity

| Field | Selected value | Evidence |
|---|---|---|
| Initial mod version | `0.1.0` | `mod.hjson` and Gradle project version |
| Bootstrap/provider API version | `bootstrap/0.1` (provisional; not Agent API v1) | `GET /api/bootstrap/v0.1/health` and `/capabilities` |
| Command schema revision | UNPINNED | provider output |
| Processor profile revision | UNPINNED | live-game capability discovery |
| Supported processor kinds | UNPINNED | tested target profiles |
| Test world/map and deterministic seed | UNPINNED | integration test fixture |
| CI integration command | `./gradlew clean test jar headlessSmoke` | `.github/workflows/ci.yml` |

## Change policy

- The selected baseline is intentionally v8 build 160.5, even though later v160.x releases exist; do not silently float to a newer build.
- A game build, source commit, mod entry mechanism or runtime platform change requires an explicit profile update and rerun of affected integration tests.
- A build artifact is identified by immutable version/commit plus SHA-256; a branch name such as `master` is not sufficient.
- Test fixtures and cached command schemas carry the profile/schema identity that produced them and are visibly marked stale when identities differ.
- The profile may list multiple supported targets, but each row must have its own reproducible build and integration evidence.
