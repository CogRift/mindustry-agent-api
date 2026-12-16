# ZIP VFS layout

## Контейнер

Один проект — один ZIP-контейнер. Предлагаемое расширение .mlogly — OPEN. Внутри только project data; сама IDE, runtime приложения, browser cache и пользовательские IDE preferences не хранятся.

## Рекомендуемое дерево

    /
      project.json
      config/
        project.yaml
        system.yaml
        variables/super.yaml
        processors/<processor-id>.yaml
        memory/topology.yaml
      code-spaces/<code-space-id>/
        code-space.yaml
        variables/global.yaml
        tasks/<task-id>/
          task.yaml
          main.mips
      libraries/<library-id>/
        library.yaml
        mips/<module-id>.mips
        blocks/<block-id>.yaml
        types/<type-id>.yaml
      rtos/
        compiler/
          compiler.conf
          pipeline.graph.json
          passes/
          schemas/
            pass-registry.version
      system/
        definitions/
        types/
        kernel/master/
        kernel/slave/
        rtos/scheduler/
        rtos/watchdog/
        rtos/shared-memory/
        rtos/protocols/
      firmware/<firmware-id>.mlog
      assets/
        draw/sources/
        draw/compiled/
        draw/manifests/
        images/
        fonts/
      build/
        graph/
        ir/
        task-splits/
        generated/
        source-maps/
        execution-threads.json
        cache/
      out/
        processors/<processor-id>.mlog
        firmware/<firmware-id>.mlog

## Назначение каталогов

- project.json: project identity, formatVersion, schemaVersion, minimum reader and archive metadata.
- config/project.yaml: game/mod target, build options, default CodeSpace, toolchain requirements.
- config/system.yaml: clusters, master/slave topology and RTOS configuration.
- config/variables/super.yaml: system-wide variable symbols/metadata.
- config/processors/: per-processor kind, role, link inventory and output mapping.
- config/memory/: expected logical memory topology and reservation policy.
- code-spaces/: user workspaces; each CodeSpace owns tasks and global namespace.
- libraries/: packages with multiple MIPS modules, exports, types and dependencies.
- rtos/compiler/: PROPOSED project-owned compiler graph and per-pass configuration. `compiler.conf` includes target clock-provider/capability requirements, `maxPracticalWait`, `sharedMemory.pageCells` (Cell-capacity units per page) and `effectSchemaVersion`; per-pass settings include `passes/mly.frame.compress.conf.json`. Pass implementations, block-family manifests, effect schema and join-table implementation remain in the IDE registry; the project only pins compatible registry/schema versions; see [compiler contracts](../compiler/proposed-contracts.md).
- system/: system-specific source and definitions. Scheduler belongs under system/rtos; compiler pipeline configuration is separate from scheduler/kernel source.
- firmware/: ready firmware source, separate from system/kernel.
- assets/: editable drawing sources and derived outputs.
- build/: all intermediate graphs, IR, split plans, generated fragments, source maps, the proposed execution-threads.json manifest and caches.
- out/: final MLOG files only. No compiler intermediates or processor config files.

## Naming and IDs

Directories and files use kebab-case. Durable IDs are UUID/opaque IDs, independent of display names. Fields use camelCase. Type names use PascalCase. Native MLOG symbol spelling is preserved. File paths should use stable IDs rather than display names so renames do not invalidate references.

## MIPS serialization

PROPOSED: .mips stores a versioned Blockly workspace serialization plus Mlogly metadata. Preserve stable block IDs, connections, shadow/default values, comments, mutation/extra state and library references. Exact envelope and whether to embed native Blockly JSON directly or normalized form is OPEN. MIPS is not a screenshot and not generated MLOG text.

## ZIP safety and atomicity

VFS writes stage a replacement archive, validate central directory, normalized paths, duplicate names, compression types and decompression limits, then atomically replace the previous archive. A failed write leaves prior project readable. ZIP64 streaming support must be tested before promising arbitrarily large project archives.

## Versioning

Separate VFS formatVersion from project schemaVersion. Subschemas may version independently. Migrations are ordered, deterministic and create a recoverable pre-migration archive. Unknown major versions open read-only rather than being silently rewritten. All project files, including system metadata, remain visible in Explorer.
