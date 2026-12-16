# Compiler pipeline

## Ordered stages

1. Load and validate ZIP VFS.
2. Build project model: CodeSpaces, tasks, libraries, system config, processors, firmware and assets.
3. Normalize Blockly MIPS workspace into block graph, preserving blockId/source origin.
4. Resolve library modules, exports, dependencies and type providers.
5. Resolve symbols: super/global/local, linked objects, functions, processor identities.
6. Bind native command IDs to active versioned game schema.
7. Infer expression/variable types and propagate Object effects.
8. Classify tasks: static/dynamic; Object path promotes static.
9. Build typed normalized IR with control flow, data flow and source mapping.
10. Validate scope, types, commands, capabilities, links, memory addresses and dependencies.
11. Estimate generated instruction cost including kernel/scheduler overhead.
12. Partition only eligible dynamic tasks at safe continuation boundaries.
13. Place static complete tasks and dynamic instances/segments on eligible processors.
14. Generate scheduler, master/mega, slave/micro, watchdog and memory protocol programs.
15. Validate and emit standalone firmware MLOG.
16. Emit final processor/firmware MLOG files.
17. Emit block → IR → segment → generated instruction source maps.
18. Re-parse and validate outputs against the active command schema and processor budget.
19. Atomically replace out files; persist intermediates/cache under build.

## Typed IR contract

Each node contains source CodeSpace/task/block IDs, control/data edges, inferred type set, scope ref, command descriptor version, processor capability effects, linked object dependencies, legal Yield boundaries, estimated instruction cost and source origin.

## Splitter contract

Input: typed IR, execution class, threadCount, target processor profiles, command costs and RTOS overhead model.

Output: segment chain, safe boundaries, per-segment instruction estimate, required capabilities, processor placement constraints, context schema and continuation map.

Static tasks bypass splitter entirely and must fit whole. Dynamic tasks may split only at proven-safe Yield points. Each instance follows the segment chain sequentially; multiple instances can be scheduled independently.

## 1000 instruction observation

The inspected upstream Mindustry source currently declares LExecutor.maxInstructions = 1000. This is a generated MLOG instruction/program-size limit in that source revision, **not 1000 Blockly blocks**. One visual block can emit several MLOG instructions, and scheduler/kernel wrappers also consume the generated budget. instructionsPerTick is a separate throughput property.

The compiler must query the live game/mod capability profile. 1000 is a verified source snapshot, not an immutable hardcoded constant.

Effective user-code budget = reported program limit − generated RTOS/runtime overhead − safety reserve. Measure actual generated output after emission; estimates guide partitioning but post-generation verification is authoritative.

## Greedy partition

Recommended policy: pack the largest safe sequential prefix that fits the remaining per-processor program budget. If too large, move the boundary back to the previous safe Yield or create more segments; then recompute because each new segment adds save/restore/dispatch code. Cost model may later use best-fit or search to reduce fragmentation, but correctness outranks packing density.

If no safe boundary fits, produce a diagnostic at the originating block. Never split static tasks or split across a live Object value.

## Build artifacts

- build/graph — normalized workspaces.
- build/ir — typed IR and symbols.
- build/task-splits — segment plans and placement.
- build/generated — intermediate MLOG fragments.
- build/source-maps — block-to-generated ranges.
- build/cache — hashes and reusable stage outputs.
- out/processors and out/firmware — final MLOG only.

Identical input sources, libraries, compiler version, game/mod schema and processor profiles must yield reproducible outputs.


## PROPOSED pipeline graph and formal stage contracts

The ordered list above is the current coarse pipeline summary. The project-resident data-driven graph, stable pass registry, formal L0–L8 IR boundaries, typed Block Environment, wait lowering, frame layout, Yield Inserter, async lowering, expanded Task Splitter/runtime contracts and execution-threads.json are specified in [PROPOSED compiler, IR and runtime contracts](proposed-contracts.md).

This addition is explicitly PROPOSED. It does not assert that individual passes or runtime services already exist. In particular, the project stores pass composition and per-project configuration under /rtos/compiler; the pass implementation code remains in the IDE registry for MVP.
