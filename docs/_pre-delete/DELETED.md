# Documentation cleanup record

Date: 2026-12-19

Removed documentation categories from `docs/`:
- Architecture decision records, architecture maps, dependency rules, and proposals.
- Assets and drawing-pipeline documentation.
- Audit/remediation notes and blocker records.
- Block, compiler, intermediate-representation, and pipeline design documentation.
- Diagnostics and implementation-progress/candidate documentation.
- Mindustry target facts and command-registry documentation.
- Project format and project-model documentation.
- Quality/performance/validation and research notes.
- RTOS, runtime, memory, topology, task, mailbox, and firmware contracts.
- UI architecture documentation.

Preserved unchanged:
- `docs/debug/agent-api.md` (source of truth, as explicitly designated by the user).
- `docs/_pre-delete/` and its pre-existing reports.

No mod source code, tests, or launch scripts were targeted by this cleanup.
