# Mindustry command registry

## Source of truth

Active game/mod is authoritative for all supported MLOG commands and serialization keys; argument names, arity, parameter types and optionality; allowed enum values, numeric bounds, integer constraints and symbol references; processor-kind/capability compatibility; stateful semantic preconditions and validation; current program instruction limit and throughput/capability profile.

IDE must not ship a permanent hand-maintained production command table. Test fixtures can exist for unit tests/offline UI but must display fixture version and cannot certify deployment.

## Provider contract

Registry core calls a provider interface. The minimal game-side mod/provider core and its test harness start in Phase 1, without modifying the built-in Logic Editor. The provider contract is implemented incrementally: early milestones expose version/capability identity and test endpoints, then the live command schema and command validation consumed by compiler work. The built-in Logic Editor bridge and invasive editor integration remain in the final ROADMAP phase.

Before the live provider exposes a required schema surface, compiler work may use fixtures or an explicitly marked temporary CLI adapter. Such data is test-only, carries an explicit fixture/version identity and cannot certify deployment. The production provider returns a complete schema revision and supports live validation of a command in target game context.

## Command descriptor

Stable command ID and native syntax/serialization key; display name/category; min/max arity and named argument list; argument IDs/names, requiredness, types and defaults; enum choices/ranges/allowed references; processor requirements and capabilities; side-effect class and output type; memory/link/variable restrictions; semantic constraints and validator revision; game/mod/API/schema identity.

Runtime variable types remain distinct from parameter-only types such as BuildingType, UnitType, Senseable, Target, Op and Comp.

## Validation

1. Command identity and syntax.
2. Arity and required/optional arguments.
3. Expression output type vs argument contract.
4. Enum/range/integer/value restrictions.
5. Variable/link/object/memory symbol existence.
6. Cell/bank bounds and connection state.
7. Processor capability and privilege requirements.
8. Cross-argument/stateful semantics.
9. Game-side live validation.

Local editor validation is immediate and uses cached metadata. Game-side validation is authoritative for current world/mod context.

## Cache

Key fields: gameVersion, modSet/version, AgentApiVersion, commandSchemaVersion, processorProfileVersion and schemaHash. Store snapshot in IndexedDB with fetchedAt, provider identity, content hash and verification status.

Invalidate on any key/hash mismatch, provider rejection or version change. Offline mode can display a stale snapshot but must label it stale/unverified. It cannot certify deployment.

The same descriptor revision drives Toolbox sockets, compiler argument lowering and Agent API validateCommand. Schema changes invalidate dependent blocks, compiler caches and generated outputs.
