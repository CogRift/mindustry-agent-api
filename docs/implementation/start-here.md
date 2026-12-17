# Implementation start guide

**Status: implementation in progress.** The first game-side provider slice is now present in the repository. This guide tracks its remaining sequence and gates.

## 1. What can start now

Phase 1 begins with a minimal game-side mod/provider core and a repeatable automated test harness. It does **not** include modifying the built-in Mindustry Logic Editor; that integration remains the final ROADMAP phase.

The repository now has a first Java mod/provider scaffold, Gradle Wrapper, unit/contract tests and a headless integration smoke test. These are the first vertical slice only; compiler, RTOS, full Agent API v1 and Logic Editor integration remain unimplemented.

## 2. First implementation sequence

### Step 0 — Pin the target

Complete [Mindustry target profile](../mindustry/target-profile.md) before relying on game-specific behavior. Record the exact game release/build and source revision, runtime platform, mod entry/package mechanism, JDK/build tool, downloaded artifacts and checksums, and the processor profiles included in the initial support matrix.

Do not substitute an unpinned upstream `master`, a community wiki value or a test fixture for a target-specific fact. When the selected game build or mod changes, update the profile and invalidate affected schema/capability fixtures.

### Step 1 — Establish a reproducible mod build

Create the smallest loadable game-side mod/provider core that works against the pinned target. Commit the build wrapper and dependency/version locks. A clean checkout must be able to build the mod using documented commands; CI must run the same commands.

The first slice must avoid patching the built-in Logic Editor. Keep game/provider logic, transport/API boundary and eventual editor bridge separately testable.

### Step 2 — Establish the real-game test harness

Add independent test layers:

- **Unit tests:** pure parsing, schema validation, serializers, bounds checks, version negotiation and state transitions.
- **Contract/property tests:** command descriptors, API envelopes, permissions/capabilities, idempotency, ownership, stale generations, and error mapping.
- **Headless/integration tests:** launch the pinned Mindustry build with the actual mod/provider, load a deterministic test world, exercise the provider, and capture structured results.
- **Regression/stress tests:** repeat the core suite; cover disconnect/reconnect, delayed or duplicated requests, stale events, unavailable links, multiple processors, memory boundaries, long runs and injected failures.

Fixtures are useful for fast isolated compiler tests, but at least one CI integration path must exercise the actual game-side provider. Every integration result records the game build, mod build, test seed/world and schema revision.

### Step 3 — Implement the first provider vertical slice

Start with observable, versioned behavior rather than the full IDE UI:

1. provider startup and a version handshake;
2. `core.getCapabilities` / provider identity sufficient to report game version, mod version, API/schema revisions and actual supported operations;
3. command-registry discovery and validation endpoints, initially covering the subset used by the first compiler tests;
4. processor discovery/state and basic link/memory inventory probes needed by integration tests;
5. structured errors, request correlation and logs for failed or rejected operations.

The versioned Agent API v1 document is still PROPOSED; its full wire format must pass its own ADR-0015 acceptance gate before being advertised as a stable implementation contract. Early provider code may use a deliberately smaller versioned bootstrap contract, but it must be documented and tested rather than presented as completed Agent API v1.

### Step 4 — Start Project/VFS work in parallel where independent

After the first build/test skeleton exists, implement ZIP adapter and project metadata as a separate workstream. Preserve the documented invariants: atomic archive replacement, path/ZIP safety, separate format/schema versions, deterministic migrations and stable opaque IDs. Do not couple VFS to the live game provider.

## 3. First implementation PR — acceptance checklist

The first implementation PR is ready to merge when all applicable items are demonstrated in CI:

- [x] The target profile pins Mindustry v8 build 160.5 and Native Arch Linux; CPU architecture and local JDK vendor remain unspecified.
- [ ] A clean checkout builds the minimal mod/provider with pinned tools and dependencies.
- [ ] The mod loads in the pinned headless/integration target without patching the built-in Logic Editor.
- [ ] A version/capability handshake returns the actual game/mod/provider identity.
- [ ] The test harness starts the actual game-side provider and records structured output.
- [ ] Unit and contract tests run automatically; the integration suite can be repeated against the same pinned world/seed.
- [ ] CI retains enough logs/artifacts to diagnose startup, handshake and regression failures.
- [ ] Test fixtures are clearly marked and cannot be mistaken for live-game validation.

The remaining unchecked items are the acceptance gate for the first implementation PR. The initial bootstrap does not claim full Agent API v1 or the full command registry.

## 4. Workstream boundaries

| Area | Start rule |
|---|---|
| Base game-side mod/provider core | Start in Phase 1 |
| Automated unit/contract/property/headless tests | Start with the mod core and expand continuously |
| Project ZIP VFS | Start in Phase 1; independent of editor patching |
| Full command registry | Build incrementally from the actual provider; fixtures are temporary and visibly unverified |
| Compiler frontend/IR | Start only against explicit typed/versioned stage contracts and a reproducible test boundary |
| Yield Inserter / Task Splitter | Respect the L0–L8 and architecture-readiness gates; do not start splitting before cost/effect/safe-point contracts |
| Master/Scheduler generation | Respect the single-writer assignment/mailbox contracts; do not implement worker-side queue claiming |
| Built-in Logic Editor modification | Final ROADMAP phase only |
| Exact dynamic Worker-group topology and target lease/quorum parameters | Final two ROADMAP items; not Phase 1 blockers |

## 5. Accepted policy vs proposed implementation details

The following policies are accepted and should not be reopened implicitly during implementation:

- Static Task: one dedicated Worker per active instance; no split and no instance multiplexing; execution state remains processor-resident at Yield.
- Static fixed-size arrays: separate Task-owned data allocation, not a continuation-frame snapshot.
- Dynamic Task: Workers remain bound to one Task definition and may sequentially multiplex only that Task's instances; dynamic Yield persists the compile-time may-write set and continuation/control state.
- Master Kernel is the sole assignment authority; Workers do not claim or steal shared work.
- Native Object-bearing Tasks are static and processor-affine; native Object references are not serialized into shared memory.
- Wait uses simulation-time `@second`; it pauses with game simulation. Yield is generated with vanilla MLOG control flow; no native `WaitI` or mod-provided Processor Yield opcode is required.

The following remain proposed/open implementation or target-validation work: dynamic frame wire/layout details, static-array descriptor ABI, exact continuation-table encoding, declarative effect-manifest acceptance, Agent API v1 acceptance, exact mailbox/queue layout, dynamic Worker-group topology, and target-specific lease/quorum parameters. Their status must be updated through the relevant ADR and tests, not inferred from the existence of prose.

## 6. Test discipline

Every test that depends on Mindustry records its pinned target identity. Prefer deterministic contract/property checks for invariants and use the live game for behavior that fixtures cannot prove. Do not mark a target-dependent behavior ACCEPTED solely because a mocked provider returned the expected shape.

On a contract change, update its normative document, the corresponding ADR/status index, and its executable tests in the same change set. When one page is explanatory only, link to the normative source rather than copying a competing definition.
