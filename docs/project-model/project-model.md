# Модель проекта

## Project
Stable project ID, displayName, VFS format version, schema version, toolchain requirements, game/mod compatibility и ссылки на конфигурацию. ID не зависит от пути/имени.

## CodeSpace
Blockly workspace и namespace, объединяющий несколько tasks, global variables и library dependencies. CodeSpace сам по себе не является программой одного процессора.

Поля: ID, имя, schema version, task refs, library refs, global namespace, build profile, optional description.

## Task
Единица планирования внутри CodeSpace. Владеет одним MIPS workspace, execution class, threadCount, entry point, priority, parameters, dependencies, resource hints и optional processor affinity.

executionClass: static или dynamic. threadCount: количество независимых экземпляров. Task split count — производная компиляции и не хранится как настройка пользователя.

## Library
Каталог-пакет с одним или несколькими MIPS-модулями, экспортируемыми функциями, block definitions, type descriptors, dependencies и version metadata. Library добавляет Toolbox category, но не изменяет универсальные base blocks.

## Processor
Логический target с processor kind, cluster ID, master/slave role, link profile, expected memory map и output identity. Физические link indices и игровые object IDs — runtime bindings, не durable source identity.

## Firmware
Отдельный root-level узел готового firmware-кода. Не является system kernel или task. Результат — один/несколько MLOG files в out/firmware.

## Asset
Исходный редактируемый материал и производные артефакты. Содержит ID, path, source hash, compiler version, target schema version, outputs and license metadata.

## Variable
Stable symbol ID, lexical name, scope (super/global/local), inferred type set, mutability, source assignment sites, owner and optional serializer descriptor.

## Инварианты

- CodeSpace владеет global namespace.
- Task instance владеет local values.
- Project/system deployment владеет super namespace.
- У dynamic task каждый instance имеет отдельный сериализуемый context.
- У static task context остаётся в processor-resident slot.
- Native Object нельзя помещать в shared memory как pointer.
- Display name может меняться; durable ID не меняется.
- IDE preferences не записываются в VFS.
- Configuration располагается отдельно от system source.
