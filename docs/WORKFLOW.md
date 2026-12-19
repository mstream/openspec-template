# Spec-as-Source Workflow Guide

This guide walks through day-to-day development with OpenSpec and the `spec-as-source` enforcement layer.

---

## 1. End-to-End Feature Workflow

### Step A — Human: Draft the Proposal & Specs
Humans work exclusively inside `openspec/`.

1. Create a branch:
   ```bash
   git checkout -b feat/user-greeting
   ```
2. Draft the change using the OpenSpec CLI (or copy templates from `openspec/schemas/spec-as-source/templates/`):
   ```bash
   openspec new change user-greeting
   ```
   Fill out:
   - `openspec/changes/user-greeting/proposal.md`
   - `openspec/changes/user-greeting/specs/greeting/spec.md` (delta format using ONLY `## ADDED/MODIFIED/REMOVED/RENAMED Requirements`, `[REQ-XXX]` IDs, `SHALL`/`MUST`, and `#### Scenario:` with `WHEN`/`THEN`)
   - `openspec/changes/user-greeting/design.md`
   - `openspec/changes/user-greeting/tasks.md`
3. Validate locally:
   ```bash
   python3 scripts/spec_guard.py validate --strict
   ```
4. Commit the proposal (no `SPEC_AGENT` needed because no files under `src/` or `tests/` are touched):
   ```bash
   git add openspec/changes/user-greeting
   git commit -m "Propose user-greeting specification"
   ```
   You can open a spec-only PR for human review before any code is generated!

### Step B — Coding Agent: Generate Code, Tests, Archive & Lock
Point your coding agent (Claude Code, Codex, Cursor, Copilot, Gemini, etc.) at `AGENTS.md` and the approved change.

The agent MUST perform:

```bash
export SPEC_AGENT=claude-code   # Valid pattern: ^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$
```

1. **Generate code and tests** at the exact declared `@generate` / `@test` paths.
   - Example canonical spec (`openspec/specs/greeting/spec.md`):
     ```markdown
     # Capability: greeting

     ## Purpose
     Produces personalized greeting messages for callers across the application.

     ### Targets
     - `@generate` `src/greeting.py`
     - `@test` `tests/test_greeting.py`

     ## Requirements

     ### Requirement: [REQ-001] Format Personalized Greeting
     The system SHALL return `"Hello, <name>!"` when given a non-empty trimmed name.

     #### Scenario: Standard name
     - **WHEN** `greet("Ada")` is called
     - **THEN** it returns `"Hello, Ada!"`
     ```
   - Example generated code (`src/greeting.py`):
     ```python
     # GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
     def greet(name: str) -> str:
         return f"Hello, {name.strip()}!"
     ```
   - Example generated test (`tests/test_greeting.py`):
     ```python
     # GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
     from src.greeting import greet

     def test_req_001_standard_greeting():
         """Verifies [REQ-001]."""
         assert greet("Ada") == "Hello, Ada!"
     ```
2. **Merge deltas into `openspec/specs/` and archive the change**:
   ```bash
   openspec archive user-greeting
   ```
   (Or move `openspec/changes/user-greeting` into `openspec/changes/archive/user-greeting` after updating `openspec/specs/greeting/spec.md`.)
3. **Regenerate the lockfile**:
   ```bash
   python3 scripts/spec_guard.py lock --agent "$SPEC_AGENT" --change-id user-greeting
   ```
4. **Verify zero drift and run tests**:
   ```bash
   python3 scripts/spec_guard.py verify --strict
   ./scripts/run-tests.sh
   ```
5. **Commit with `SPEC_AGENT` exported**:
   ```bash
   git add openspec src tests
   git commit -m "Implement user-greeting from spec"
   ```
   The `prepare-commit-msg` hook automatically appends `Generated-By: claude-code`.

### Step C — Push & CI Verification
```bash
git push -u origin feat/user-greeting
```
`.githooks/pre-push` validates strict lockfile sync, commit trailers, spec-change coupling, and OpenSpec CLI strict rules before bytes leave your machine. GitHub Actions re-runs the exact same checks plus optional LLM semantic drift auditing.

---

## 2. Direct Canonical Spec Edits (Small Changes)

For tiny behavior refinements you can edit `openspec/specs/<capability>/spec.md` directly:
- Local `pre-commit` allows spec-only commits with a **WARNING** reminding you to regenerate before pushing.
- `pre-push` and CI fail until a coding agent regenerates code/tests, updates `openspec/spec-lock.json`, and commits with `Generated-By: <agent>`.

---

## 3. Bugfix Regeneration (Code-Only Fix)

- **Preferred**: Add the missing edge case as a new `#### Scenario:` in the canonical spec, then regenerate code, re-lock, and commit.
- **Exception** (when the spec was already unambiguous and the agent simply produced buggy code):
  Commit with BOTH trailers:
  ```text
  Fix greeting trimming bug

  Generated-By: claude-code
  Spec-Regenerate-Reason: Implementation did not strip whitespace as required by [REQ-001].
  ```
  Both `pre-push` and CI allow code-only diffs when paired with `Generated-By:` and a non-empty `Spec-Regenerate-Reason:`.

---

## 4. Running the Rebuild Test

Periodically verify your specs are truly the source of truth:

1. Remove all generated files (keeping `.gitkeep`):
   ```bash
   find src tests -type f ! -name '.gitkeep' -delete
   ```
2. Ask a fresh agent session (with no prior chat context) to read `AGENTS.md`, `openspec/config.yaml`, and `openspec/specs/`, then regenerate all declared `@generate` and `@test` targets.
3. Run:
   ```bash
   SPEC_AGENT=rebuild-check python3 scripts/spec_guard.py lock --agent rebuild-check
   python3 scripts/spec_guard.py verify --strict
   ./scripts/run-tests.sh
   ```
4. If the agent gets behavior wrong or has to guess, refine the specification until the Rebuild Test passes cleanly.

---

## 5. Multi-Language Test Configuration

`scripts/run-tests.sh` always runs the template's guard test suite (`scripts/tests/`). To wire in your project's tests, set `test_command` in `openspec/spec-policy.json`:

| Stack | `test_command` |
| --- | --- |
| Python | `"pytest"` |
| Node / TypeScript | `"npm test"` or `"pnpm test"` |
| Go | `"go test ./..."` |
| Rust | `"cargo test"` |
| Java / Gradle | `"./gradlew test"` |

You can also override it per invocation with `SPEC_TEST_CMD="..." ./scripts/run-tests.sh`.

---

## 6. Troubleshooting

| Error | Cause & Fix |
| --- | --- |
| `Direct edits to managed code/test files are blocked!` | You staged edits under `src/` or `tests/` without `SPEC_AGENT`. Revert the manual edit, update the spec, and have a coding agent regenerate with `export SPEC_AGENT=<agent>`. |
| `Partial staging detected on watched files` | A staged spec/code/lockfile also has unstaged edits. Run `git add <file>` (or restore) so the staged tree matches the working tree. |
| `Code file ... has drifted from lockfile hash` | Code was modified after locking. Either regenerate via agent and re-run `spec_guard.py lock --agent "$SPEC_AGENT"`, or discard the edit. |
| `Orphan generated code file ...` | A file exists in `src/` or `tests/` that is not listed under `### Targets` in any canonical spec. Add it to its spec's `@generate`/`@test` list or remove it. |
| `Requirement [REQ-XXX] ... is not referenced in any linked @test file` | Every `[REQ-XXX]` must appear in at least one `@test` file owned by that spec. |
| `Active unarchived OpenSpec change(s) present alongside generated code edits` | Merge delta specs into `openspec/specs/` and archive the folder into `openspec/changes/archive/` before pushing code edits. |
| `Commit ... modifies managed files without a valid Generated-By: trailer` | Amend the commit with `SPEC_AGENT=<agent> git commit --amend` (or add `Generated-By: <agent>` in the trailer block). |
| Local hooks aren't running | Run `./scripts/setup.sh` and check `git config --get core.hooksPath` outputs `.githooks`. |
