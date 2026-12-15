# Mindustry command registry

## Source of truth

Active game/mod is authoritative for all supported MLOG commands and serialization keys; argument names, arity, parameter types and optionality; allowed enum values, numeric bounds, integer constraints and symbol references; processor-kind/capability compatibility; stateful semantic preconditions and validation; current program instruction limit and throughput/capability profile.

IDE must not ship a permanent hand-maintained production command table. Test fixtures can exist for unit tests/offline UI but must display fixture version and cannot certify deployment.

## Provider contract

Registry core calls a provider interface. The eventual Mindustry editor-modification mod is one provider and is scheduled in the last ROADMAP phase. Earlier compiler work may use fixtures or an explicitly marked temporary CLI adapter.

Provider returns complete schema revision and supports live validation of a command in target game context.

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
