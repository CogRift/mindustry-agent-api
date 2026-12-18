# Mlogly

Mlogly — проектируемая веб-IDE, компилятор и генератор RTOS для Mindustry Logic (MLOG). Назначение — авторинг, сборка и явная отладка многопроцессорных систем Mindustry.

## Статус

**Game-side provider в разработке.** В `main` находится базовый Agent API v1 provider для Mindustry 160.5; ветка `feat/schematic-base64` добавляет нативный импорт/экспорт схем. Это ещё не интегрированный релиз: ADR-0015 остаётся PROPOSED; session/idempotency state пока не переживают рестарт, object/build surface остаётся ограниченным, встроенный Logic Editor bridge не завершён. IDE, compiler и RTOS также не реализованы.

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
- [Agent API v1 candidate and remaining gaps](docs/implementation/agent-api-v1-candidate.md)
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


## Current game-side provider

The game-side mod targets **Mindustry v8 build 160.5** and **Java 17**. Current development branch version: **0.2.0**. The built-in Logic Editor remains unchanged.

### Native Arch build

Requirements: JDK 17 or newer, curl, unzip, and a POSIX shell. Gradle 9.3.1 is pinned by the committed wrapper.

```sh
./gradlew clean test jar
./gradlew headlessSmoke
```

The build downloads the official v160.5 API/server JARs, verifies SHA-256, compiles against the game JAR as compileOnly, and does not package Mindustry classes into the mod.

### Local endpoints

- `GET /api/bootstrap/v0.1/health`
- `GET /api/bootstrap/v0.1/capabilities`
- `POST /api/v1/agent`
- `ws://127.0.0.1:<ephemeral-port>/api/v1/events` (порт публикуется через bootstrap capabilities)

Agent API v1 candidate currently covers core, processors, live command discovery/validation, memory, supported objects, sampled debug trace, WebSocket trace/state subscriptions and guarded source upload. Both transports bind only to `127.0.0.1`; HTTP requires Bearer authentication and WebSocket authentication uses a dedicated subprotocol, never a URL token. Browser origins are restricted to loopback and JSON request bodies are capped at 1 MiB. Mutations require an idempotency key. Program updates require explicit commit plus expected revision.

The live headless test runs the actual Mindustry v160.5 server and exercises HTTP and WebSocket authentication, subscriptions, API discovery and MLOG validation. See [the candidate contract and precise gaps](docs/implementation/agent-api-v1-candidate.md); do not treat this candidate as the completed final mod or full IDE/compiler/RTOS release.
