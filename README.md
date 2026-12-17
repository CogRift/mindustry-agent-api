# Mlogly

Mlogly — проектируемая веб-IDE, компилятор и генератор RTOS для Mindustry Logic (MLOG). Назначение — авторинг, сборка и явная отладка многопроцессорных систем Mindustry.

## Статус

**Архитектурное проектирование; первый vertical slice game-side provider реализуется.** IDE, compiler, RTOS и полный Agent API v1 ещё не реализованы. Этот репозиторий содержит спецификацию и начальный мод-провайдер, а не готовую систему.

Метки решений: **ACCEPTED** — подтверждено владельцем проекта; **PROPOSED** — архитектурная рекомендация; **OPEN** — требуется решение или проверка; **DEFERRED** — сознательно отложено.

## Архитектурные инварианты

- Один проект — один ZIP VFS. IDE не хранится внутри проекта.
- Blockly MIPS — визуальный исходник. CodeSpace объединяет задачи и global-переменные.
- Library — каталог с несколькими MIPS-модулями, экспортами блоков, функций и типов.
- Static task не делится: один Worker закреплён за одним экземпляром, его execution context остаётся processor-resident и не сохраняется на Yield. Fixed-size local arrays хранятся в выделенной Task memory.
- Dynamic task сохраняет/восстанавливает изменённый context на Yield и может делиться на последовательные сегменты; один Worker multiplex-ит только instances своей Task.
- threadCount — число выделяемых Worker ресурсов, а не универсальное число Task Instances или сегментов. Static instance требует dedicated Worker; dynamic instances создаются отдельно.
- Любая переменная с нативным Mindustry Object-типом автоматически переводит задачу в static.
- Переменные имеют уровни super, global и local; тип выводится из присваиваний и контрактов блоков.
- Cell (64) и bank (512) — физические формы общей shared-memory модели.
- Команды и семантическая валидация берутся из активной игры/мода, а не из захардкоженной таблицы IDE.
- UI использует MD3 Expressive через единый design-system adapter.
- Mindustry-мод, модифицирующий встроенный редактор, находится в последней фазе ROADMAP.

## Навигация

- [Старт реализации: preflight и первый vertical slice](docs/implementation/start-here.md)
- [Mindustry target profile](docs/mindustry/target-profile.md)
- [Phase 1 provider implementation](docs/implementation/phase-1-provider-slice.md)
- [Архитектура](docs/architecture/overview.md)
- [Модульная карта](docs/architecture/module-map.md)
- [Зависимости](docs/architecture/dependency-rules.md)
- [Модель проекта](docs/project-model/project-model.md)
- [ZIP VFS](docs/project-format/vfs-layout.md)
- [Task / Task Instance / Worker execution](docs/runtime/task-model.md)
- [PROPOSED: Dynamic Task Instance continuation frame schema](docs/runtime/frame-schema.md)
- [Static Task-owned data memory and shared-memory inventory](docs/runtime/shared-memory.md)
- [ADR-0016: Worker context dispatch](docs/architecture/adr/0016-task-instance-worker-context.md)
- [Переменные и вывод типов](docs/runtime/variables-and-types.md)
- [Подключённые блоки процессора](docs/runtime/processor-links.md)
- [Пайплайн компиляции](docs/compiler/pipeline.md)
- [L0–L8 contracts](docs/compiler/ir/L0-L8.contracts.md)
- [IR invariants](docs/compiler/ir/invariants.md)
- [Compiler architecture readiness](docs/compiler/architecture-readiness.md)
- [PROPOSED: формальные compiler/IR/runtime-контракты](docs/compiler/proposed-contracts.md)
- [Effects join table — explanation](docs/compiler/effects.join.table.md)
- [Effects join table — machine-readable JSON](docs/compiler/effects.join.table.json)
- [Диагностика и привязка ошибок](docs/diagnostics/diagnostic-contract.md)
- [Контракт RTOS](docs/rtos/kernel-contract.md)
- [Предложения по координации и отказоустойчивости](docs/architecture/proposals/coordination-and-failover.md)
- [Базовые блоки и libraries](docs/blocks/base-blocks-and-libraries.md)
- [Реестр команд](docs/mindustry/command-registry.md)
- [Agent API](docs/debug/agent-api.md)
- [MD3 UI](docs/ui/architecture.md)
- [Drawing assets](docs/assets/drawing-pipeline.md)
- [Производительность и тесты](docs/quality/performance-and-validation.md)
- [Mindustry и Fandom research](docs/research/mindustry-sources.md)
- [ADR](docs/architecture/adr/decision-log.md)
- [Roadmap](ROADMAP.md)

## Именование и форматы

Каталоги и файлы используют **kebab-case**. Поля сериализованных данных — camelCase. Имена сущностей — стабильные opaque IDs, независимые от отображаемых имён. Нативные символы Mindustry сохраняют точное написание.

Контейнер — ZIP. Расширение .mlogly — PROPOSED/OPEN. .mips — версионированное сериализованное Blockly workspace с Mlogly metadata; точная схема envelope — OPEN.

## Источники истины

Активная игра/мод — источник командной схемы, аргументов, значений и runtime-валидации. Исходники Mindustry и официальная Logic Wiki объясняют поведение конкретной версии; Fandom и community wiki — вторичные справочники, требующие проверки версии. См. [исследование источников](docs/research/mindustry-sources.md).


## First implementation slice

The repository now contains the first Java game-side provider module. It targets **Mindustry v8 build 160.5** and **Java 17**. The built-in Logic Editor is not modified.

### Native Arch build

Requirements: JDK 17 or newer, curl, unzip, and a POSIX shell. Compile output targets Java 17; the wrapper also runs on JDK 21. Gradle 9.3.1 is pinned by the committed wrapper.

```sh
./gradlew clean test jar
```

The build downloads the official v160.5 Mindustry.jar into build/target, verifies its SHA-256, compiles against it as compileOnly, and does not package the game classes into the mod.

### Headless integration smoke test

```sh
./gradlew headlessSmoke
```

This downloads the official v160.5 server-release.jar, verifies its SHA-256, launches it in a temporary working directory with the built mod, probes the authenticated bootstrap endpoints, checks the server command, and shuts the process down.

### Bootstrap provider

The first provisional protocol is bootstrap/0.1, not Agent API v1:

- GET /api/bootstrap/v0.1/health
- GET /api/bootstrap/v0.1/capabilities

The HTTP listener binds only to 127.0.0.1. Every endpoint requires a Bearer token stored in the mod's private configuration directory. The token is generated on first launch and the file is restricted to owner read/write on POSIX filesystems. The port defaults to 8769 and can be overridden with MLOGLY_AGENT_PORT.

No CORS origins, external bind address, arbitrary proxy, command execution endpoint, or filesystem API is exposed in this slice.
