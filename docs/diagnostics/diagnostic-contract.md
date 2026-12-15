# Diagnostics and compiler console contract

## Diagnostic record

Каждая диагностика — отдельная структурированная запись, а не только строка лога.

Обязательные поля:
- code — стабильный машинный код;
- severity — error, warning, info или hint;
- message — краткий текст;
- stage — этап compiler/runtime;
- projectId, codeSpaceId, taskId — контекст, если известен;
- blockId — исходный Blockly block, если ошибка связана с исходным кодом;
- sourceLocation — исходная позиция/путь;
- generatedLocation — MLOG-файл, segment и диапазон инструкций, если уже сгенерированы;
- processorId and segmentId — target контекст, если применимо;
- relatedDiagnostics — связанные ошибки/предупреждения;
- details — типизированные сведения: expected/actual, allowed values, source schema version, memory/link ID.

## Mapping lifecycle

Block ID фиксируется в normalized graph и переносится в typed IR. Каждая lowering/optimization операция должна сохранять source origin set. При разбиении task на сегменты mapping сохраняет и task ID, и segment ID. При генерации MLOG compiler записывает диапазоны выходных инструкций, происходящие из исходного блока.

Если оптимизация объединяет несколько блоков, generated instruction range ссылается на набор исходных block IDs. Если один блок порождает несколько участков MLOG, mapping содержит все участки. Потеря mapping — дефект compiler stage, а не допустимый null.

## Классы ошибок

- VFS_* — повреждённый архив, версия схемы, путь, migration.
- SYMBOL_* — неразрешённая переменная/функция/link.
- TYPE_* — несовместимость типов, union, неверный command parameter.
- TASK_* — invalid execution class, illegal split, missing serializer, thread placement.
- MEMORY_* — bounds, allocation overlap, missing/invalid marker, unavailable block.
- LINK_* — missing, duplicate, wrong type, stale binding, count mismatch.
- COMMAND_* — arity, argument, enum/range, capability или semantic validation.
- RTOS_* — queue/state transition, watchdog, heartbeat, continuation schema.
- AGENT_* — transport, authentication, operation failure, unsupported capability, trace gap.

Коды стабильны между версиями; текст сообщения может локализоваться.

## Console behavior

Консоль группирует записи по build stage и severity. Выбор ошибки переводит пользователя к исходному Blockly block или MLOG generated range. Для одной причины downstream cascade errors могут группироваться, но исходные записи остаются доступными.

Не показывать «успешная компиляция» при наличии blocking error. Warning не маскирует error. Временная недоступность game provider отделяется от невалидной команды: cached validation помечается stale/unverified.

## Runtime diagnostics

Runtime-события включают timestamp/tick, processor, cluster, task/instance/segment, memory/link ID и operation/trace sequence. Watchdog и Agent API должны различать failed, stalled, offline, timeout и unknown outcome. Timeout мутации — это unknown до проверки operation status, а не автоматический failure.
