# ADR decision log

| ADR | Topic | Status |
|---|---|---|
| [0001](0001-zip-vfs.md) | ZIP VFS; IDE outside project | ACCEPTED; extension and exact MIPS envelope OPEN |
| [0002](0002-naming.md) | kebab-case paths, serialized naming and stable IDs | ACCEPTED |
| [0003](0003-task-execution.md) | Static/dynamic task semantics, Yield and threadCount | ACCEPTED; static clone capacity OPEN |
| [0004](0004-variables-and-inference.md) | super/global/local scopes and type inference | ACCEPTED; cross-cluster consistency OPEN |
| [0005](0005-memory-inventory.md) | Unified cell/bank inventory and startup markers | ACCEPTED; marker location OPEN |
| [0006](0006-command-registry.md) | Game-sourced command registry and validation | ACCEPTED |
| [0007](0007-agent-api.md) | CLI host API over HTTP and WebSocket | ACCEPTED transport; detailed wire contract PROPOSED in docs/debug/agent-api.md |
| [0008](0008-md3.md) | MD3 Expressive adapter | ACCEPTED; concrete component library OPEN |
| [0009](0009-mod-last.md) | Mindustry editor-modification mod is the last phase | ACCEPTED |
| [0010](0010-compiler-pipeline-contracts.md) | Data-driven pass graph and L0–L8 stage contracts | PROPOSED |
| [0011](0011-wait-clock-and-lowering.md) | wait via @second polling; no native WaitI | PROPOSED |
| [0012](0012-async-and-failover-tradeoffs.md) | Yield-in-try and cold-standby trade-offs | PROPOSED |\n| [0013](0013-frame-schema.md) | Sectioned, versioned dynamic frame and page allocation | PROPOSED |\n| [0014](0014-effect-manifests.md) | Declarative block effects and safe-point join algebra | PROPOSED |\n| [0015](0015-agent-api-v1.md) | Namespaced Agent API v1 wire contract | PROPOSED |

Compiler pass composition, formal IR stages, wait clock semantics, frame schema, effect manifests and Agent API v1 are tracked in ADR-0010–0015. Their status remains PROPOSED until explicit acceptance and target-game validation.

Every ADR follows decision → reason → alternatives → cost/risk. An OPEN implementation detail does not revoke the accepted high-level decision.
