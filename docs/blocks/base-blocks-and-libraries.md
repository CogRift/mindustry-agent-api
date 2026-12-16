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
- threadCount and task instance identity;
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

Every registered block family supplies a declarative manifest. Compiler passes consume descriptors; they do not hardcode concrete block IDs or per-block effect/safe-point behavior. The manifest is part of the IDE block registry and is versioned by `blockManifestVersion` and `effectSchemaVersion`.

Example family manifest:

```yaml
blockFamily: "mlog.memory"
blockManifestVersion: 1
effectSchemaVersion: 1
blocks:
  - blockId: "mlog.memory.read"
    lowering: "read cell @addr -> @result"
    effectClass: "readOnly"
    safePointAfter: "always"
    serializable: true
  - blockId: "mlog.memory.write"
    lowering: "write @value @addr"
    effectClass: "nonIdempotentWrite"
    safePointAfter: "afterCommit"
    serializable: true
```

A block descriptor additionally declares input/output types, requiredCapabilities, loweringId, costModel, serializer requirements and any indivisible lowering-group identity. A block can use a scalar `effectClass`; a composite block may declare `effectClasses[]`. Compiler normalizes both into an EffectSet using [effects.join.table](../compiler/effects.join.table.json).

### safePointAfter policy

- `always`: a Processor Yield safe point is required immediately after the block, provided the boundary is not inside an indivisible lowering group.
- `afterCommit`: insert the safe point only after the externally visible effect has completed and its commit/acknowledgement point is reached.
- `never`: the block has no legal safe point immediately after it; it must remain inside its declared indivisible region.
- `conditional`: Yield Inserter decides from CFG, liveness, budget, exception and effect constraints.

Default policy by effect:
- `pure`, `readOnly`, `idempotentWrite` → `always`, unless inside an indivisible lowering group.
- `nonIdempotentWrite` → `afterCommit`.
- `blocking` → `afterCommit` (after the suspension has completed or after the operation's scheduler handoff transition).
- `throws` → `never` inside an active try-region; outside try, only after the exceptional handler/failure transition is committed.

### Block-family lowering / effects / safe-point map

| Block family / operation | Lowering pattern | Effect class baseline | safePointAfter |
|---|---|---|---|
| Literals, arithmetic, comparison, boolean and bitwise expressions | Native expression operations / temporary value graph | pure | always (unless grouped) |
| Local variable read/write | Local symbol load/store | pure for read; write effect follows storage/alias contract | always after completed write |
| Global/super variable access | Shared-memory read/write protocol | readOnly for read; idempotentWrite or nonIdempotentWrite per descriptor | always for read; afterCommit for write |
| Cell/bank read | Bounds-checked memory read lowering | readOnly | always |
| Cell/bank write | Bounds-checked memory write lowering | idempotentWrite only when overwrite semantics prove it; otherwise nonIdempotentWrite | always if idempotent; afterCommit if non-idempotent |
| If/switch/loop/break/continue | Explicit CFG branches and backedges | pure unless body contains effects | conditional; unbounded loop backedges require Processor Yield |
| Function call/return | Call frame and continuation lowering | Inherits transitive callee EffectSet | Conditional on live state/serializer; use callee safe points |
| wait(duration) | Deadline capture + @second comparison loop | blocking | afterCommit after each Processor Yield / scheduler handoff transition |
| wait until(condition) | ConditionWait + timed re-evaluation policy | blocking plus condition-read effect | afterCommit after each scheduled poll/handoff |
| yield | Processor Yield for all tasks; dynamic additionally saves continuation + RTOS handoff | blocking | always |
| spawn | Allocate/publish instance record and enqueue READY | nonIdempotentWrite | afterCommit only after the child record is fully initialized/published |
| join | WAITING_JOIN state and child completion checks | blocking; throws if child failure is propagated | afterCommit after suspension/completion transition |
| cancel/stop | Version-validated lifecycle transition and cleanup | idempotentWrite where repeated request is safe; throws if cleanup fails | afterCommit after cleanup/finally completes |
| try/catch/finally/raise | Explicit exception state and continuation branches | throws; body effects are preserved | never inside active try; outside only after handler/failure transition |
| Sensor/radar/lookup/fetch/query | Native command descriptor lowering | Usually readOnly; must come from registry | always after completed read |
| Building control/config/property write | Native control command lowering | idempotentWrite or nonIdempotentWrite according to descriptor | afterCommit for writes |
| Unit control/locate/bind | Native unit command lowering | Registry-defined; control writes are not assumed pure | Descriptor-defined; respect Object affinity |
| Spawn bullet/unit/wave, explosion, world mutation | Native world-operation lowering | nonIdempotentWrite unless registry proves otherwise | afterCommit |
| Draw / marker / flush | Buffer and native draw command lowering | Registry-defined; flush may be externally observable | Preserve buffer order; afterCommit after flush |
| Print / format / message flush / locale output | Text-buffer and output lowering | Registry-defined; output side effects are not assumed replay-safe | afterCommit after flush |
| Sound/music | Native audio command lowering | Registry-defined; default conservative nonIdempotentWrite | afterCommit after completed command |
| Sync/client data | Native sync/client command lowering | Registry-defined | afterCommit at protocol commit boundary |
| Library function/intrinsic | Expand or call according to export descriptor | Transitive join of implementation effects | Inherit safe points and serializer constraints |

Unknown effect classification is conservative: it cannot be treated as pure, replay-safe or freely movable across a safe point. Each concrete registered block descriptor includes loweringId/lowering, input/output types, effectClass(es), safePointAfter, serializable, costModel, requiredCapabilities and serializer constraints. The registry grows by adding descriptors; the compiler's implementation does not need a new hardcoded branch for every block ID.

See [effects.join.table](../compiler/effects.join.table.json), [IR invariants](../compiler/ir/invariants.md) and [command registry](../mindustry/command-registry.md).



The Yield Inserter needs a machine-readable descriptor for every available block. The following table defines the minimum mapping by operation family; concrete native commands inherit their exact effect/cost/capability descriptors from the active command registry. An example family must not be treated as an exhaustive list of op IDs.

| Block family / operation | Lowering pattern | Effect class baseline | Safe-point behavior |
|---|---|---|---|
| Literals, arithmetic, comparison, boolean and bitwise expressions | Native expression operations / temporary value graph | pure | No safe point required by itself |
| Local variable read/write | Local symbol load/store | pure for read; write effect follows storage/alias contract | Boundary after write only if value state is serializable and ordering is preserved |
| Global/super variable access | Shared-memory read/write protocol | readOnly for read; idempotentWrite or nonIdempotentWrite per descriptor | Never split inside a multi-cell record transaction; use declared consistency boundary |
| Cell/bank read | Bounds-checked memory read lowering | readOnly | Safe after completed read; preserve address and source mapping |
| Cell/bank write | Bounds-checked memory write lowering | idempotentWrite only when overwrite semantics prove it; otherwise nonIdempotentWrite | Safe only after complete record write/commit protocol |
| If/switch/loop/break/continue | Explicit CFG branches and backedges | pure unless body contains effects | Potentially unbounded loop backedges require safe point |
| Function call/return | Call frame and continuation lowering | Inherits transitive callee effects; throws if applicable | Safe only when call state and live values are serializable; never split inside atomic lowering |
| wait(duration) | Deadline capture from @second + polling loop | blocking | Contains wait safe point; static path busy-polls, dynamic path may enter WAITING_TIMER |
| wait until(condition) | ConditionWait + timed re-evaluation policy | blocking plus condition-read effects | Dynamic WAITING_CONDITION uses waitUntilPollSeconds; external subscription is deferred to v2 |
| yield | Continuation save + RTOS handoff for dynamic; no-op scheduling boundary for static | blocking | Explicit safe point |
| spawn | Allocate/publish instance record and enqueue READY | nonIdempotentWrite for creation/publication | Safe only after child record is fully initialized and published |
| join | WAITING_JOIN state and child completion checks | blocking, throws on failed child if propagated | Mandatory safe point before suspension |
| cancel/stop | Version-validated lifecycle transition and cleanup | idempotentWrite where repeated request is safe; throws if cleanup fails | Cancellation is observed at next safe point; finally/cleanup must run |
| try/catch/finally/raise | Explicit exception state and continuation branches | throws; body effects are preserved | Yield inside try prohibited by default; cleanup/finally region is indivisible under default policy |
| Sensor/radar/lookup/fetch/query | Native command descriptor lowering | Usually readOnly; must come from registry | External sensor wait polls at configured period; no implicit subscription |
| Building control/config/property write | Native control command lowering | idempotentWrite or nonIdempotentWrite according to command descriptor | Safe only after the command completes; replay requires declared effect |
| Unit control/locate/bind | Native unit command lowering | Registry-defined; control writes are not assumed pure | Safe boundary only where object affinity and effects allow |
| Spawn bullet/unit/wave, explosion, world mutation | Native world-operation lowering | nonIdempotentWrite unless registry proves otherwise | Never replay after ambiguous completion without checkpoint |
| Draw / marker / flush | Buffer and native draw command lowering | Registry-defined; flush may be externally observable | Preserve draw-buffer order; safe point only after flush/commit boundary |
| Print / format / message flush / locale output | Text-buffer and output lowering | Registry-defined; output side effects are not assumed replay-safe | Safe only after completed flush boundary |
| Sound/music | Native audio command lowering | Registry-defined; default conservative nonIdempotentWrite | Do not move/replay across safe points without descriptor permission |
| Sync/client data | Native sync/client command lowering | Registry-defined | Requires explicit protocol boundary; do not infer atomicity |
| Library function/intrinsic | Expand or call according to export descriptor | Transitive effect union of implementation | Inherit callee safe points and serializer constraints |

Unknown effect classification is conservative: it cannot be treated as pure, replay-safe or freely movable across a safe point. Each concrete registered block descriptor must include its lowering ID, input/output types, effectClass, costModel, requiredCapabilities, serializer requirements and safe-point constraints. See [command registry](../mindustry/command-registry.md) and [IR invariants](../compiler/ir/invariants.md).


## Versioned block-family effect manifests — PROPOSED

Every registered block family publishes a manifest from the IDE/block registry. Compiler passes resolve descriptors from that manifest; they do not hardcode concrete block IDs or their lowering/effects.

Each manifest carries `blockFamily`, `blockManifestVersion`, `effectSchemaVersion` and a list of block descriptors. A descriptor declares `blockId`, lowering descriptor/ID, input/output types, `effectClass`, `safePointAfter`, serializability/serializer requirements, `requiredCapabilities[]`, costModel and optional replayPolicy.

Allowed `safePointAfter` values: `always`, `afterCommit`, `never`, `conditional`. Default mapping: pure/readOnly/idempotentWrite → always unless inside an indivisible group; nonIdempotentWrite → afterCommit; blocking → afterCommit; throws → never inside try by default and always after the handler/region boundary.

Composite AST/IR operations use normalized `effectClasses[]` from the versioned [effects.join.table](../compiler/effects.join.table.md). A new effect class requires an `effectSchemaVersion` increment; an incompatible manifest is rejected. Adding a block is a registry-manifest change, not a compiler source-code change.
