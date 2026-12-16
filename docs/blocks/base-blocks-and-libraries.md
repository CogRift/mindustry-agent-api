# Universal base blocks and libraries

## Rule

Every CodeSpace has the same base block catalog. A target processor's capabilities may make a block unavailable at compile/deploy time, but the base language cannot differ by CodeSpace. Libraries add Toolbox categories and blocks; they never replace or redefine base blocks.

## Base categories

### IO / memory
- read/write cell;
- read/write bank;
- logical shared-memory address and typed physical address;
- bounds-aware cell index 0–63 and bank index 0–511;
- link/memory inventory lookup;
- super/global variable read/write via their memory regions.

### Control
- if/else;
- switch/case/default;
- break/continue;
- return;
- task Yield and continuation boundary;
- function call/return.

### Sensing
- processor time/tick and runtime identity;
- processor coordinates/state;
- linked building/object state and sensed properties;
- flags and game-defined sensing.
Object-returning paths carry Object type effect.

### Math / logic
- arithmetic and unary operators;
- comparisons;
- Boolean expressions;
- bitwise/shift operations under Mindustry numeric semantics;
- conversions and selectors defined by native descriptors.

### Thread / task
- if/while/do-while;
- try/catch as Mlogly control flow lowered to explicit status/branch handling where native MLOG has no matching primitive;
- spawn/join or equivalent task-instance operations;
- threadCount as requested Worker-resource count, independent Task Instance IDs and segment count;
- Yield, continuation and cancellation/status checks.

### Optional shared categories
- draw and draw flush;
- print and print flush;
- unit control;
- lookup and content resolution;
- pack/unpack;
- library-specific value serializers and helper blocks.

Native command arguments, values and semantics are attached from the active command registry. A block can be visible but marked unsupported for a selected processor profile with a precise diagnostic.

## MIPS and Blockly

Each task owns one Blockly workspace serialized in .mips. Serialization preserves block IDs, connections, shadow blocks, mutation/extra state, comments, fields and library references. Exact .mips envelope is OPEN; recommended to store versioned Blockly workspace data plus Mlogly metadata.

## Library package structure

A library is a directory containing multiple MIPS modules, exports, types, dependencies, docs and examples. Its manifest records stable library ID, version, compatibility, exported function/block/type IDs and dependency constraints.

Loading a library registers a Toolbox category. Exported functions appear as callable blocks with declared parameters and return type descriptors. Internal helper modules remain private unless exported.

Library-defined types declare storage class: native Number; native Object; or serializable numeric record with explicit field layout and serializer. Wrapping a native Building/Unit reference does not remove Object semantics; such a type still promotes a using task to static.

## Extension constraints

- Library IDs, block IDs and type IDs are stable and namespaced.
- Base block semantics cannot be mutated by library.
- A custom wrapper for a native command is a separate block with explicit contract.
- Dependencies form a DAG; cyclic dependency is an error with path.
- Numeric record types are dynamic-safe only when serializer and copy semantics are fully declared.

## Lowering, effects and safe-point contract — PROPOSED

Every registered block family publishes a declarative manifest in the IDE block registry. Compiler passes consume descriptors; they do not hardcode concrete block IDs or their lowering/effects. The contract is versioned by `blockManifestVersion` and `effectSchemaVersion`.

Each descriptor declares:
- `blockId` and stable `loweringId`/lowering descriptor;
- `inputTypes[]` and `outputTypes[]`;
- `effectClass` or normalized `effectClasses[]`;
- `safePointAfter`;
- serializability and serializer requirements;
- `requiredCapabilities[]`;
- `costModel`;
- optional `replayPolicy`;
- optional indivisible lowering-group identity.

Example:

```yaml
blockFamily: "mlog.memory"
blockManifestVersion: 1
effectSchemaVersion: 1
blocks:
  - blockId: "mlog.memory.read"
    loweringId: "mlog.memory.read.v1"
    inputTypes: ["number"]
    outputTypes: ["number"]
    effectClass: "readOnly"
    safePointAfter: "always"
    serializable: true
    requiredCapabilities: ["memory.cell.read"]
    costModel: { instructionEstimate: 1 }
  - blockId: "mlog.memory.write"
    loweringId: "mlog.memory.write.v1"
    inputTypes: ["number", "number"]
    outputTypes: []
    effectClass: "nonIdempotentWrite"
    safePointAfter: "afterCommit"
    serializable: true
    requiredCapabilities: ["memory.cell.write"]
    costModel: { instructionEstimate: 1 }
```

### safePointAfter policy

- `always`: a candidate execution-class-specific safe point immediately after the block, unless inside an indivisible lowering group; static retains its dedicated instance, dynamic may persist/switch contexts.
- `afterCommit`: only after an externally visible effect has completed/committed.
- `never`: no safe point immediately after this block; it remains inside an indivisible/protected region.
- `conditional`: Yield Inserter decides using CFG, budget, liveness, serializers and exception-region constraints.

Defaults:
- `pure`, `readOnly`, `idempotentWrite` → `always`, unless inside an indivisible group.
- `nonIdempotentWrite` → `afterCommit`.
- `blocking` → `afterCommit`; wait/yield have their own explicit suspension lowering.
- `throws` → `never` at the throw operation itself unless its effect is committed; loop-safe Yield points remain allowed inside active try/catch/finally when the exception/control state is persisted.

The manifest declares candidate safe-point boundaries; it cannot force a Yield where CFG/effect ordering/context/exception-region proof forbids one. Compiler-generated potentially unbounded loops and wait polling loops have mandatory execution-class-specific Yield on their backedges. Static safe points retain the same processor-resident Task Instance and never serialize its context or release its Worker. Dynamic safe points persist the compiler-derived may-write set and control state, publish the Worker outbox result and return to the embedded dispatcher using vanilla MLOG control flow.

### Block-family lowering / effects / safe-point map

| Block family / operation | Lowering pattern | Effect class baseline | safePointAfter / yield rule |
|---|---|---|---|
| Literals, arithmetic, comparison, boolean and bitwise expressions | Native expression operations / temporary value graph | pure | always unless grouped into an indivisible lowering |
| Local variable read/write | Local symbol load/store | pure for local state; shared aliases inherit storage effect | always after completed write where serializable |
| Global/super variable access | Shared-memory read/write protocol | readOnly for read; idempotentWrite or nonIdempotentWrite per descriptor | always for read; afterCommit for write |
| Cell/bank read | Bounds-checked memory read lowering | readOnly | always after complete read |
| Cell/bank write | Bounds-checked memory write lowering | idempotentWrite only if overwrite semantics prove it; otherwise nonIdempotentWrite | always if idempotent; afterCommit otherwise |
| If/switch/loop/break/continue | Explicit CFG branches and backedges | pure unless body has effects | conditional; every potentially unbounded backedge has mandatory Yield; static remains on its dedicated instance, dynamic saves context |
| Function call/return | Static processor-resident call state; dynamic serializable call frame/continuation | Transitive join of callee effects | Conditional; dynamic call state must be serializable across Yield, static remains resident |
| wait(duration) | Capture double simulation-clock deadline once; compare `@second < deadline` | blocking | Yield on each polling backedge; static retains same resident instance with no context save, dynamic persists may-write set/control and returns to same-Task dispatcher |
| wait until(condition) | Versioned snapshot + explicit condition re-evaluation | blocking + condition-read effects | Yield on every poll; static remains on its dedicated instance, dynamic saves may-write set/control and may schedule another instance of the same Task |
| yield | Static: retain processor-resident execution state. Dynamic: persist compiler-derived may-write set + continuation/control state; publish Worker outbox; jump to embedded dispatcher | blocking | always; static never switches instance, dynamic may multiplex only same-Task instances |
| spawn | Allocate/init/publish instance record and enqueue READY | nonIdempotentWrite | afterCommit only after the child record is completely published |
| join | WAITING_JOIN state and child completion checks | blocking; throws if child failure is propagated | Mandatory Yield; static keeps its dedicated instance resident, dynamic saves context and yields to same-Task dispatcher |
| cancel/stop | Version-validated lifecycle transition and cleanup | idempotentWrite when repeated request is safe; throws if cleanup fails | afterCommit after cleanup/finally completes |
| try/catch/finally/raise | Explicit exception state and continuation branches | throws; body effects are preserved | raise is not itself a safe point; loop-safe Yield preserves handler/pending/finally state (resident for static, serialized for dynamic) |
| Sensor/radar/lookup/fetch/query | Native command descriptor lowering | Registry-defined; commonly readOnly | after completed read; external wait polls at configured interval |
| Building control/config/property write | Native control command lowering | idempotentWrite or nonIdempotentWrite per command descriptor | afterCommit |
| Unit control/locate/bind | Native unit command lowering | Registry-defined; control writes are not assumed pure | Descriptor-defined; preserve native Object affinity |
| Spawn bullet/unit/wave, explosion, world mutation | Native world-operation lowering | nonIdempotentWrite unless registry proves otherwise | afterCommit; no replay after ambiguous commit |
| Draw / marker / flush | Buffer and native draw command lowering | Registry-defined; flush can be externally observable | Preserve buffer order; afterCommit after flush |
| Print / format / message flush / locale output | Text-buffer and output lowering | Registry-defined; output side effects are not assumed replay-safe | afterCommit after flush |
| Sound/music | Native audio command lowering | Registry-defined; conservative nonIdempotentWrite default | afterCommit after command completion |
| Sync/client data | Native sync/client command lowering | Registry-defined | afterCommit at the declared protocol commit boundary |
| Library function/intrinsic | Expand or call according to export descriptor | Transitive join of implementation effects | Inherit safe points and serializer constraints |

Unknown effect classification is conservative: it cannot be treated as pure, replay-safe or freely movable across a safe point. Adding a block consists of adding a versioned manifest descriptor, not a new hardcoded compiler branch.

The normative composition rules are [effects.join.table.json](../compiler/effects.join.table.json), explained in [effects.join.table.md](../compiler/effects.join.table.md). See also [IR invariants](../compiler/ir/invariants.md) and the [command registry](../mindustry/command-registry.md).
