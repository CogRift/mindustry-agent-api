# Agent API verified contracts

Файл содержит только стабильные факты контракта API: shape запросов/ответов, обязательные поля, коды ошибок и инварианты. Состояние конкретных запусков, processor IDs, program revisions, координаты, размеры конкретных объектов, timestamps и счётчики тестов сюда не записываются.

`operation | verified contract`

commands.validateCommand | Response exposes `valid`, `instructionCount`, `validationComplete` and `diagnostics`; unresolved native argument references can leave semantic validation incomplete and report `NATIVE_ARGUMENT_REFERENCE_UNRESOLVED`.
build.buildBlock | Preview returns an accepted result without committing; commit requires `meta.idempotencyKey` and `expectedProgramRevision`; successful commit changes the program revision; stale expected revision returns HTTP 409 `STALE_PROGRAM_REVISION`.
debug.getTrace | Requires the session identifier in request metadata (`meta.sessionId`); a missing session returns `SESSION_REQUIRED`; debug sessions expire automatically.
world.query.tile | Request `{x,y}`; response includes `{x,y,type,rotation,team}` and may include nullable `health` and `config`; empty tiles return both as `null`.
world.query.blocksInRadius / world.query.blocksInRadiusNext | Initial request requires `{x,y,radius}` and accepts optional `types` and `chunkSize`; next-page request requires `{cursor}`. Response shape is `{cursor,blocks,total,hasMore}`. Expired or unknown cursors return HTTP 410 `CURSOR_EXPIRED`.
world.query.blocksInRect | Request `{start:{x,y},end:{x,y}}`, optional `types` and `chunkSize`; response shape is `{cursor,blocks,total,hasMore}`. `end` must not precede `start`; oversized rectangles return `QUERY_TOO_LARGE`.
world.query.worldSnapshot | Request `{start:{x,y},end:{x,y},chunkSize}`; response shape is `{cursor,tiles,total,hasMore}`.
world.query.links | Request `{x,y}`; response shape is `{links:[...]}`. Each link exposes target coordinates/type, `linkType` (`adjacent`, `power`, `logic`, or `liquid`), `linkedTo[]`, optional name and validity. Results combine `Building.proximity` (physical adjacency, including item-conveyor neighbors; `adjacent` or `liquid`), `Building.power.links` (`IntSeq` of packed tile positions; indexed with `get(i)`, not foreach; `power`), and `LogicBuild.links` (`logic`). Live verification on Mindustry 160.5 observed committed links immediately after commit, without an extra-tick delay.
config.get | Request `{x,y}`; response shape is `{current,type}`.
config.listPossible | Accepts either `{x,y}` or `{type}`; response exposes `{values,multi,supportsSetVar,type}`.
display.getContent | Request `{x,y}`; response exposes `{type,width,height,pixelsBase64,texts,drawOpsCount,lastFlushTick,textCaptureComplete,coordinateSystem}`. `coordinateSystem` is `bottom-left-origin, y-up`.
display.getPixels | Request `{x,y,format}`; supported formats are `png`, `base64` and `rgba`. Response shape is `{width,height,data,format,coordinateSystem}`; PNG data is base64-encoded and decodes to RGBA pixels. `coordinateSystem` is `bottom-left-origin, y-up`.
display.getContent / display.getPixels | For the same framebuffer, `pixelsBase64` from `display.getContent` and `data` from `display.getPixels` with `format=png` contain the same PNG bytes.
world.edit.place / world.edit.destroy / world.edit.modify / world.edit.commit | Preview requests return `{previewId,willPlace,willDestroy,willModify,overlaps,warnings,nonUnitBlocks,placed,failed}` without changing the world. `world.edit.commit` requires `{previewId,confirm:true}` and `meta.idempotencyKey`; successful commits return `{previewId:null,placed,destroyed,modified,failed}`. Missing confirmation returns `CONFIRMATION_REQUIRED`; unknown or expired previews return HTTP 410 `PREVIEW_EXPIRED`; preview lifetime is 60 seconds.
config.setBatch | Request `{blocks:[{x,y,config}],preview?}`; multi-entry batches require `preview:true` and otherwise return HTTP 409 `PREVIEW_REQUIRED`. Preview uses the world-edit preview response; commit applies the configuration batch and reports changed buildings in `modified[]` and failures in `failed[]`. Commit uses `world.edit.commit` with `confirm:true` and `meta.idempotencyKey`.
world.edit.select / world.edit.selectionInfo / world.edit.selectionCopy | Selection creation returns `{selectionId,count,bounds}`; `selectionInfo` accepts `{selectionId,offset?,limit?}` and returns `{blocks,total}`; `selectionCopy` returns `{blocks,origin,bounds}`.
world.edit.selectionMirror / world.edit.selectionRotate / world.edit.selectionSaveToSchematic / world.edit.selectionClear | Mirror accepts `{selectionId,axis}`; rotate accepts `{selectionId,quarterTurns}`; both return `{blocks}` without changing the world. Schematic export accepts `{selectionId,name,tags?}` and returns `{schematicId,base64}`. Clear accepts `{selectionId}` and returns `{ok}`.

<!-- SHA-256 push verification: 2026-12-20 -->
