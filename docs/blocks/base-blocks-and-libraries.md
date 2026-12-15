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
