# Drawing asset pipeline

## Source of truth

Keep raw editable artwork, vectors and fonts in assets/. Compiled points/commands are derived data and can always be regenerated. Do not retain only compiled drawing output.

Proposed layout:
- assets/draw/sources — editable source drawings;
- assets/draw/compiled — point lists, shape/draw commands and switch/dispatch structures;
- assets/draw/manifests — dimensions, layers, hash and compiler metadata;
- assets/images — imported images;
- assets/fonts — font files and license metadata.

## Pipeline

Source → normalize coordinates/layers → resolve fonts and colors → target-aware draw lowering → point/command generation → optional dispatch structure → generated cost report → cache manifest.

Compiled record contains assetId, source path/hash, normalized source hash, asset compiler version, target game/mod schema, output hash, coordinate system, dimensions, generated instruction/point count and diagnostics.

If source hash differs from compiled manifest, rebuild. Also invalidate when pipeline version or relevant command schema changes.

## Editor

A vector/drawing editor is recommended. Initial contract: layers, shapes, coordinates, text, font selection, grouping and export. Concrete editor/library is OPEN; compare SVG/Canvas and export fidelity on realistic assets.

## Runtime cost

Drawing commands consume the same generated MLOG program budget. A complex drawing may require a separate task/function and affect placement or split planning. Asset pipeline reports generated instruction cost before deployment.
