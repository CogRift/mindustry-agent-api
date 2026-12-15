# Mindustry research sources

Research snapshot: 2026-12-16. GitHub master and community wiki content can change; production behavior records must pin exact release/commit and mod set.

## Source hierarchy

1. Running active game/mod introspection — authoritative for current installation.
2. Mindustry source and release-specific API docs — authoritative evidence for that code revision.
3. Official Mindustry Logic Wiki — explanatory reference; may lag source.
4. Mindustry Fandom, Steam guides and community wikis — secondary sources for terminology, examples and historical notes; verify version before use.

Fandom is included as requested, but it does not replace the game/mod command registry.

## Findings checked

### MLOG value types
Official logic glossary documents two primary runtime categories: number and Object. Numbers use 64-bit floating point; bitwise operations have signed 64-bit integer semantics. String and live Building/Unit are Object-like runtime values. Parameter types (for example BuildingType, UnitType, Senseable, Target, Op, Comp) must not be confused with runtime variable values.

References:
- https://mindustrygame.github.io/wiki/logic/1-glossary/
- https://mindustrygame.github.io/wiki/logic/3-variables/
- https://mindustrygame.github.io/docs/mindustry/logic/LVar.html
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LVar.java

### Implicit variable creation and links
The official variables guide describes assignment creating variables implicitly, matching the requested Python-like workflow. Logic links expose names that resolve to Building objects; exact link names/indices belong to processor context.

References:
- https://mindustrygame.github.io/wiki/logic/3-variables/
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LAssembler.java

### Processor counters and per-tick budget
The Logic Wiki documents @counter as the next line/instruction position (program counter), not a count of executed instructions. It documents @ipt as instructions executed per tick (60 ticks/second), with base values Micro=2, Logic=8 and Hyper=25. @tick is elapsed map ticks. These values are profile/version dependent; query active game/mod.

The current upstream LExecutor source has one instruction array, one counter variable and one ipt value per executor. runOnce() advances the current counter as an instruction executes. LogicBuild owns one LExecutor and executes its instruction loop only while enabled.

References:
- https://mindustrygame.github.io/wiki/logic/3-variables/
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LExecutor.java
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java

### Building control and master fencing candidate
Current upstream LExecutor.ControlI implements building control and records the disabler when changing enabled. A non-privileged processor may control only a valid linked/in-range building under the current link/team/range rules. LogicBuild.updateTile() runs the instruction loop only when enabled is true. This suggests control enabled false plus authoritative read-back may be a fencing candidate for cold standby, but must be validated on the target game/mod and link profile.

References:
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LExecutor.java
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/world/blocks/logic/LogicBlock.java

### Instruction count
The inspected upstream LExecutor source currently defines maxInstructions = 1000. It is a generated instruction/program limit, not a Blockly block count. Game/mod runtime query remains mandatory.

Reference:
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LExecutor.java#L2252-L2264

### Memory capacity
The inspected upstream Blocks source configures Memory Cell=64 and Memory Bank=512. Mlogly must query the active game/mod capability profile before depending on those values.

Reference:
- https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/content/Blocks.java

### Community/Fandom cross-check
Community pages checked as secondary context:
- https://mindustry.fandom.com/wiki/Logic_Processor
- https://mindustry.fandom.com/wiki/Micro_Processor
- https://mindustry.fandom.com/wiki/Memory_Cell
- https://mindustry.fandom.com/wiki/Memory_Bank
- https://mindustry.fandom.com/wiki/Logic_Display
- https://github.com/sbxte/MLogWiki (community v7-oriented guide, under development)

Fandom retrieval is not consistently available to automated readers, so these URLs are discovery/cross-check references, not verified current specifications.

## Research protocol

For every game-specific behavior: record game release/commit, mod set and platform; inspect source/API and, when available, query the live game provider; compare with official Logic Wiki; use Fandom/community pages to locate examples or version history; note conflicts as OPEN; add regression fixtures tied to exact source version.

Registry and memory/processor capability caches invalidate when version or schema hash changes.
