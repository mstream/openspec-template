# Tasks: <Change Title>

> Remind the executing agent: export `SPEC_AGENT=<agent-name>`, include
> `GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY`
> in every generated non-binary file, and NEVER use `git commit --no-verify`.

## 1. Code & Test Generation
- [ ] 1.1 Generate/update `src/<module>` implementing `[REQ-001]` with the required `GENERATED FROM SPEC:` header.
- [ ] 1.2 Generate/update `tests/<module_test>` with the required `GENERATED FROM SPEC:` header and explicit `[REQ-001]` traceability references.

## 2. Spec Sync, Archive & Lock
> Tip: Once code/tests and canonical specs are ready, `./spec finish --agent "$SPEC_AGENT"` runs archiving, locking, verification, tests, and committing (with provenance) in a single command.

- [ ] 2.1 Merge delta specs into `openspec/specs/<capability>/spec.md` (with `## Purpose`, `### Targets`, and `## Requirements`).
- [ ] 2.2 Archive this change folder via `openspec archive <change-id>` (or move to `openspec/changes/archive/`).
- [ ] 2.3 Run `python3 scripts/spec_guard.py lock --agent "$SPEC_AGENT"` to update `openspec/spec-lock.json`.

## 3. Verification
- [ ] 3.1 Run `python3 scripts/spec_guard.py verify --strict` and confirm zero drift.
- [ ] 3.2 Run `./scripts/run-tests.sh` and confirm all tests pass.
- [ ] 3.3 Run `openspec validate --all --strict` (if `openspec` CLI is installed).
