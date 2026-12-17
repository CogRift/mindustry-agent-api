# Phase 1 — Native game-side provider slice

**Status: initial implementation submitted.** This page describes only the first provider bootstrap, not the completed Agent API or the complete Phase 1 exit criteria.

## Target

- Mindustry v8 build 160.5 (strict runtime compatibility gate).
- Native desktop deployment target: Arch Linux.
- Java 17 bytecode and Gradle Wrapper 9.3.1.
- The built-in Logic Editor is not modified.

## Module layout

- mod.hjson: Java-mod metadata and main-class entry point.
- MloglyAgentMod: Mindustry lifecycle integration and server console status command.
- AgentTokenStore: per-mod Bearer token generation and POSIX owner-only permissions.
- AgentHttpServer: loopback-only HTTP listener and bootstrap protocol.
- TargetBuild: strict game version/build/revision compatibility gate.
- src/test: target-gate, credential-store and HTTP contract tests.
- scripts/headless-smoke.sh: real Mindustry headless startup and authenticated HTTP test.
- .github/workflows/ci.yml: repeatable Linux CI entry point.

## Bootstrap protocol 0.1

All endpoints are GET-only and require Authorization: Bearer <token>.

| Endpoint | Contract |
|---|---|
| GET /api/bootstrap/v0.1/health | Liveness, provider identity and running game version |
| GET /api/bootstrap/v0.1/capabilities | Implemented bootstrap operations, exact game build and security/binding metadata |

The listener binds to 127.0.0.1 only. It does not emit CORS headers and it does not expose a network bind option. Default port: 8769; override with MLOGLY_AGENT_PORT. The token is generated once and stored under the Mindustry mod's configuration folder; logs disclose the path, never the token.

The capabilities document reports only core.ping and core.getCapabilities. Command discovery, processor discovery, memory, object access, mutations, event streaming and Agent API v1 are not claimed by this slice.

## Build and verification

    ./gradlew clean test jar
    ./gradlew headlessSmoke

Builds download the pinned official game/server JARs on demand and verify their published SHA-256 digests before use. The game JAR is compile-only and is not included in the mod artifact.

The headless test uses an isolated temporary working directory under `build/` and the actual Mindustry v160.5 server release. On failure it retains `server.log`, which the workflow uploads as an artifact. It verifies:
- mod class load and server-side command registration;
- loopback bootstrap startup;
- unauthenticated request rejection;
- authenticated health/capabilities response;
- exact game version and implemented-capability list;
- process shutdown.

CI currently targets a Linux runner; native Arch desktop execution is the deployment target and remains to be verified on the user's actual Arch installation.
