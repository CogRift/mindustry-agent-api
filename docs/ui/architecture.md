# UI architecture — Material Design 3 Expressive

## Required workspaces

Distinct tabs and work areas, not nested dashboard cards:
- Explorer — all project files and directories, including system/technical metadata.
- Blockly MIPS editor — visual block workspace.
- MLOG editor/view — generated or opened text scripts.
- Compiler console — errors, warnings, stage output and navigation to source blocks.
- Settings — project/system/processor/library/editor settings.
- Debug / Agent API — processors, memory inspector, variables, trace and controls.

Blocks ↔ MLOG split view is a layout mode. Each pane has independent selection and scroll state. Tabs have stable IDs, title, dirty state and explicit close action. Closing unsaved source requires save/discard/cancel decision.

## MD3 Expressive adapter

Use a maintained MD3 Expressive web component library if it meets browser/accessibility/theming requirements. A single adapter owns all tokens and any missing components; other modules do not import raw vendor controls.

Adapter exposes semantic color roles; typography scale; spacing/density; shape/radius; elevation/surfaces; enabled/hover/focus/pressed/selected/disabled/loading/error states; motion tokens and reduced-motion behavior; keyboard/focus/accessibility semantics.

No per-element hardcoded colors, margins, radii, fonts, shadows or animation durations. No global styling outside design-system layer.

Blockly canvas theme derives from the same semantic tokens. MLOG text editor uses the same typography/focus/selection/diagnostic contracts. No nested card dashboard or fake panels inside panels.

## State ownership

VFS: project sources. IDE-local settings: tabs, split ratio, panel sizes, theme, zoom and last selection. Diagnostics are derived. Runtime debug state remains in session and is not saved to project unless user exports a trace.

## Performance

Virtualize/lazy-load large Explorer trees, MLOG documents, diagnostics and trace tables. Decouple Blockly rendering from analysis/compile. UI events must not trigger whole-project compile. Concrete vendor library selection is OPEN pending evaluation of MD3 Expressive coverage, maintenance and accessibility.
