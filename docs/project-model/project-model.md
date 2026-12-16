# Модель проекта

## Project
Stable project ID, displayName, VFS format version, schema version, toolchain requirements, game/mod compatibility и ссылки на конфигурацию. ID не зависит от пути/имени.

## CodeSpace
Blockly workspace и namespace, объединяющий несколько tasks, global variables и library dependencies. CodeSpace сам по себе не является программой одного процессора.

Поля: ID, имя, schema version, task refs, library refs, global namespace, build profile, optional description.

## Task
Логическое описание программы внутри CodeSpace. Владеет MIPS workspace, execution class, `threadCount` (запрошенным количеством Worker ресурсов), entry point, priority, parameters, dependencies, resource hints и optional processor affinity.

`executionClass`: static или dynamic. `threadCount`: число выделяемых Worker, не число запусков задачи. Число Task Instances создаётся отдельно операциями start/spawn. Segment count — производная компиляции и не хранится как пользовательская настройка.

## Task Instance
Отдельный запущенный экземпляр Task с уникальным `instanceId`, lifecycle state, continuation и независимым context. Context принадлежит Task Instance, а не Worker; разные instances не разделяют local state.

## Worker
Исполнительный ресурс, состоящий из одного processor или processor group, определённой compiler splitting/placement. Master Kernel назначает READY Task Instance на совместимый Worker; Worker исполняет один instance context за раз и может переключаться на другой после Yield.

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
- Task Instance владеет local values и persistent context.
- Project/system deployment владеет super namespace.
- У каждого Task Instance собственный context независимо от execution class.
- На Yield compiler-derived may-write set сохраняется в context; restore/read set вычисляется отдельно.
- Worker исполняет один Task Instance context за раз; один instance не назначается двум Worker одновременно.
- Master Kernel является единственным assignment authority; Worker не claim-ят общую очередь.
- Native Object нельзя помещать в shared memory как pointer; Object-bearing Task остаётся static/processor-affine.
- Display name может меняться; durable ID не меняется.
- IDE preferences не записываются в VFS.
- Configuration располагается отдельно от system source.
