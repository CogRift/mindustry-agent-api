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
| wait(duration) | Deadline capture from @second + polling loop; mandatory Processor Yield on loop backedge | blocking | One yielded polling pass per processor execution slice for static; dynamic additionally enters WAITING_TIMER via RTOS Yield |
| wait until(condition) | ConditionWait + timed re-evaluation policy | blocking plus condition-read effects | Dynamic WAITING_CONDITION uses waitUntilPollSeconds; external subscription is deferred to v2 |
| yield | Processor Yield for all tasks; dynamic additionally saves continuation + RTOS handoff | blocking | Explicit safe point; static remains resident, dynamic transfers scheduling ownership |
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
