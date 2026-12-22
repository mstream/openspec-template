# AGENTS.md — Spec-as-Source Constitution

This repository enforces a **Spec-as-Source** workflow (Tessl-inspired, built on OpenSpec). Every AI coding agent operating in this repository MUST follow these rules without exception.

---

## 1. Core Invariants

1. **Specifications are the single source of truth.** Canonical behavior lives under `openspec/specs/<capability>/spec.md`.
2. **Humans edit specifications; coding agents edit code and tests.** Only coding agents modify files under `src/` and `tests/`, and only in direct fulfillment of an approved specification.
3. **Zero drift.** `src/`, `tests/`, `openspec/specs/`, and `openspec/spec-lock.json` MUST remain synchronized.
4. **Never bypass safeguards.**
   - NEVER pass `--no-verify` to `git commit` or `git push`.
   - NEVER hand-edit `openspec/spec-lock.json` — always regenerate it via `python3 scripts/spec_guard.py lock --agent "$SPEC_AGENT"`.
   - NEVER disable checks in `openspec/spec-policy.json` or `.github/workflows/` unless explicitly instructed by a human to change repository policy.

---

## 2. Specification Format

### Canonical Specs (`openspec/specs/<capability>/spec.md`)

Keep ONLY `## Purpose` and `## Requirements` as level-2 (`##`) headings for strict compatibility with `openspec validate --strict`:

```markdown
# Capability: <capability-name>

## Purpose
<Clear description of what this capability does (minimum 20 characters, no TBD/TODO).>

### Targets
- `@generate` `src/<path-to-module>`
- `@test` `tests/<path-to-test>`

## Requirements

### Requirement: [REQ-001] <Short Descriptive Title>
The system SHALL <mandatory, testable behavior using SHALL or MUST>.

#### Scenario: <Scenario Name>
- **WHEN** <trigger or precondition>
- **THEN** <observable expected outcome>
```

Rules:
- Every requirement header MUST include a globally unique ID in square brackets matching `[A-Z][A-Z0-9_-]*-\d+` (e.g., `[REQ-001]`, `[AUTH-012]`).
- Every requirement body MUST contain `SHALL` or `MUST` (RFC 2119).
- Every requirement MUST include at least one `#### Scenario:` with both `- **WHEN**` and `- **THEN**`.
- Every `@generate` target MUST live under a managed code directory (`src/`).
- Every `@test` target MUST live under a managed test directory (`tests/`).
- No two canonical specs may claim the same target file.

### Delta Specs (`openspec/changes/<change-id>/specs/<capability>/spec.md`)

Use ONLY these level-2 headings:
- `## ADDED Requirements`
- `## MODIFIED Requirements`
- `## REMOVED Requirements`
- `## RENAMED Requirements`

Record planned file targets using HTML comments (`<!-- @generate src/... -->` and `<!-- @test tests/... -->`).

---

## 3. Generated File Headers

Every non-binary file created or edited under `src/` or `tests/` MUST contain the exact marker pointing to its owning canonical spec within the **first 20 lines**, using the language's native comment syntax:

```text
GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY
```

Examples:
- Python / Shell / YAML: `# GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY`
- TypeScript / JS / Go / Rust / Java / C: `// GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY`
- HTML / XML / Markdown: `<!-- GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY -->`
- SQL / Lua: `-- GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY`

Do NOT leave orphan files in `src/` or `tests/` that are not declared in a canonical spec's `### Targets`.

---

## 4. Test Traceability

Every `[REQ-XXX]` declared in a canonical spec MUST appear (as `[REQ-XXX]` or `REQ-XXX`) inside at least one of that spec's declared `@test` files. Prefer placing the ID in test names, docstrings, or comments directly on the test that verifies the requirement.

---

## 5. Mandatory Agent Execution Workflow

> **Shortcut:** After generating code/tests (steps 1–2) and updating canonical specs, you can run steps 3–6 in one command via:
> ```bash
> ./spec finish --agent "$SPEC_AGENT"
> ```
> (Pass `--reason "<explanation>"` for pure bugfix regenerations, or `--no-commit` to stop before committing.)

When asked to implement or apply a change:

1. **Identify yourself**: export a valid agent name (matching `^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$`):
   ```bash
   export SPEC_AGENT=claude-code   # or codex, cursor, gemini, copilot, etc.
   ```
2. **Generate implementation and tests** strictly matching the declared `@generate` and `@test` targets, with required `GENERATED FROM SPEC:` headers and `[REQ-XXX]` test references.
3. **Sync canonical specs & archive active change**:
   - Merge delta specs into `openspec/specs/<capability>/spec.md`.
   - Archive the active change folder using `openspec archive <change-id>` (or move `openspec/changes/<change-id>` to `openspec/changes/archive/<change-id>`).
   - Active unarchived change folders are forbidden when committing/pushing generated code edits.
4. **Lock specifications and generated artifacts**:
   ```bash
   python3 scripts/spec_guard.py lock --agent "$SPEC_AGENT"
   ```
   (Optionally pass `--change-id <change-id>` to record provenance.)
5. **Semantic self-audit (before locking & committing)**:
   Perform an independent line-by-line audit (ideally via a fresh read-only review pass or subagent) comparing every added or modified canonical spec requirement and `#### Scenario:` against `src/` and `tests/`:
   - Verify exact numeric values, signs (`+` vs `-`), units, and boundary inequalities (`<` vs `<=`).
   - Verify test tolerances match the spec strictly (never looser than specified).
   - Verify every scenario clause, edge case, and invalid/error input named in the spec has an explicit verifying assertion in the linked `@test` file(s).
   - Verify no contradictions, unrequested behavior, or leftover removed APIs remain.
   - If an LLM API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY`) is configured locally, run `./spec finish --agent "$SPEC_AGENT" --semantic` (or `./spec check --semantic` after committing) to catch semantic drift before pushing.
6. **Verify zero drift and run tests**:
   ```bash
   python3 scripts/spec_guard.py verify --strict
   ./scripts/run-tests.sh
   ```
   If the `openspec` CLI is installed, also run:
   ```bash
   openspec validate --all --strict
   ```
7. **Commit with provenance**:
   Keep `SPEC_AGENT` exported when running `git commit`. The `prepare-commit-msg` hook automatically appends:
   ```text
   Generated-By: <agent-name>
   ```
   All staged managed files and lockfile updates MUST match the working tree (no partial staging).

---

## 6. Bugfix Regeneration Policy

- **Preferred**: Clarify the spec by adding a new scenario or refining the requirement in `openspec/specs/<capability>/spec.md`, then regenerate code, re-lock, and commit.
- **Exception (pure implementation bug where the spec is already exact and unambiguous)**: An agent may regenerate `src/` or `tests/` without modifying `openspec/specs/` ONLY if the commit message includes both:
  ```text
  Generated-By: <agent-name>
  Spec-Regenerate-Reason: <clear explanation of why implementation violated the existing spec>
  ```

---

## 7. The Rebuild Test

Any canonical spec set should survive the Rebuild Test:
1. Delete everything in `src/` and `tests/` (except `.gitkeep`).
2. Start a fresh agent session with only `AGENTS.md`, `openspec/config.yaml`, and `openspec/specs/`.
3. Regenerate code and tests, lock with `scripts/spec_guard.py lock --agent "$SPEC_AGENT"`, verify zero drift, and run `./scripts/run-tests.sh`.

If the fresh agent cannot reproduce equivalent behavior, the specification is underspecified — improve the spec rather than hiding knowledge in code comments or chat history.
