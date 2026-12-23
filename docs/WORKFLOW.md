# Spec-as-Source Workflow Guide

This guide walks through day-to-day development with OpenSpec and the `spec-as-source` enforcement layer.

The repository includes a **`./spec`** workflow CLI that orchestrates `git`, `openspec`, `scripts/spec_guard.py`, and `./scripts/run-tests.sh` so you don't have to memorize low-level commands. Every mutating command supports `--dry-run`, and `./spec status` always prints the next recommended step.

| Command | Who | Orchestrates |
| --- | --- | --- |
| `./spec init` | Human | `./scripts/setup.sh` + scaffold Antigravity workspace skills under `.agents/skills/` |
| `./spec status` | Anyone | Git branch/dirty/upstream state + `spec_guard.py` status + next-step hint |
| `./spec new <change-id>` | Human | `git checkout -b feat/<change-id>` + `openspec new change <change-id>` (or template scaffold) |
| `./spec propose [change-id]` | Human | `spec_guard.py validate --strict` + `openspec validate --all --strict` + `git add` + `git commit` |
| `./spec finish [change-id] --agent <id>` | Agent | Archive change + `spec_guard.py lock` + `spec_guard.py verify --strict` + `openspec validate` + `./scripts/run-tests.sh` + optional `--semantic` drift audit + `git add` + `SPEC_AGENT=<id> git commit` |
| `./spec audit` | Agent | Validate strictly (`spec_guard.py` + `openspec`) + generate local semantic drift audit bundle/prompt for a fresh read-only review subagent (**no API key required**) |
| `./spec sync-template` | Anyone | Check (`--check`) or apply upstream template improvements from `openspec/template-sync.json` without overwriting project-owned files or stack customizations |
| `./spec check` | Anyone | `spec_guard.py validate --strict` + `openspec validate --all --strict` + `spec_guard.py verify --strict` + `./scripts/run-tests.sh` + local semantic drift audit (auto when an LLM API key env var is set, or required via `--semantic`) |
| `./spec push` | Anyone | `./spec check` (including `--semantic` / `--no-semantic` / `--base-ref`) + `git push -u origin <current-branch>` |
| `./spec rebuild` | Anyone | Delete non-exempt files in `src/` & `tests/` + print Rebuild Test instructions |

---

## 1. End-to-End Feature Workflow

### Step A — Human: Draft the Proposal & Specs
Humans work exclusively inside `openspec/`.

1. Create a feature branch and scaffold the change:
   ```bash
   ./spec new user-greeting
   ```
   *(Pass `--no-branch` to stay on your current branch, or `--branch <name>` for a custom branch name.)*

   Fill out:
   - `openspec/changes/user-greeting/proposal.md`
   - `openspec/changes/user-greeting/specs/greeting/spec.md` (delta format using ONLY `## ADDED/MODIFIED/REMOVED/RENAMED Requirements`, `[REQ-XXX]` IDs, `SHALL`/`MUST`, and `#### Scenario:` with `WHEN`/`THEN`)
   - `openspec/changes/user-greeting/design.md`
   - `openspec/changes/user-greeting/tasks.md`
2. Validate and commit the proposal (no `SPEC_AGENT` needed because no files under `src/` or `tests/` are touched):
   ```bash
   ./spec propose
   ```
   *(Auto-detects `user-greeting` when it is the only active change; override the commit message with `-m "..."` or validate without committing using `--no-commit`.)*

   You can open a spec-only PR for human review before any code is generated!

### Step B — Coding Agent: Generate Code, Tests, Archive & Lock
Point your coding agent (Claude Code, Codex, Cursor, Copilot, Gemini, etc.) at `AGENTS.md` and the approved change.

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
2. **Run the mandatory local semantic audit** before finalizing: run `openspec validate --all --strict` (if installed) first to finalize spec wording, then invoke `/spec-audit` (`./spec audit` + a fresh read-only review subagent — **no external LLM API key required**). Verify every changed requirement's exact signs, numeric values, units, boundaries, strict tolerances, and direct verifying assertions in the owning spec's declared `@test` files with zero contradictions or unrequested behavior. Loop until `PASS`.
3. **Archive, lock, verify, run tests, and commit in one command**:
   ```bash
   ./spec finish --agent claude-code
   ```
   *(Pass `--semantic` to run `scripts/semantic_audit.py --working-tree --require-key` before committing, `--base-ref <ref>` to override the base commit, `-m "Implement user-greeting from spec"`, `--no-commit`, or `--skip-tests`.)*

   Under the hood, `./spec finish` runs:
   - `openspec archive user-greeting --yes` (passing `--skip-specs` if canonical specs already exist, or moving to `openspec/changes/archive/` when `openspec` isn't installed)
   - `python3 scripts/spec_guard.py lock --agent claude-code --change-id user-greeting`
   - `python3 scripts/spec_guard.py verify --strict` and `openspec validate --all --strict`
   - `./scripts/run-tests.sh`
   - `python3 scripts/semantic_audit.py --working-tree --require-key` (when `--semantic` is passed)
   - `git add -A -- openspec src tests` and `SPEC_AGENT=claude-code git commit` (never `--no-verify`)

### Step C — Push & CI Verification
```bash
./spec push
```
Runs `./spec check` (which automatically runs `scripts/semantic_audit.py` whenever `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY` is set; pass `--semantic` to require it or `--no-semantic` to skip it, and `--base-ref <ref>` to choose a base ref) and then `git push -u origin <current-branch>`. `.githooks/pre-push` validates strict lockfile sync, commit trailers, spec-change coupling, and OpenSpec CLI strict rules before bytes leave your machine. GitHub Actions re-runs the exact same checks plus optional LLM semantic drift auditing.

---

## 2. Antigravity Slash Commands

`./spec init` scaffolds seven repo-level Antigravity workspace skills under `.agents/skills/<name>/SKILL.md` (committed to git so fresh clones have them immediately) without modifying `openspec/config.yaml` or the `spec-as-source` schema:

| Slash Command | Purpose |
| --- | --- |
| `/spec-bootstrap <target platform & tech stack>` | Configures a freshly cloned repo for your stack by updating `openspec/config.yaml`, `openspec/spec-policy.json`, optional test runner scripts, `.gitignore`, and `.github/workflows/spec-guard.yml` without modifying `src/` or `tests/`. |
| `/spec-draft <change-id> [description]` | Runs `./spec new` if needed, asks clarifying questions, drafts `proposal.md`, delta specs, `design.md`, and `tasks.md`, and validates strictly without touching `src/` or `tests/`. |
| `/spec-review [change-id or capability]` | Audits an active change or canonical spec for strict format compliance, unique `[REQ-XXX]` IDs, ambiguity, edge cases, and Rebuild Test readiness. |
| `/spec-implement [change-id]` | Syncs canonical specs, generates code/tests with `GENERATED FROM SPEC:` headers and `[REQ-XXX]` traceability, requires `/spec-audit` to pass, and runs `./spec finish --agent antigravity`. |
| `/spec-refine <capability> [change]` | Updates a small, focused canonical spec directly under `openspec/specs/`, validates strictly, and points you to `./spec propose --canonical` + `/spec-implement`. |
| `/spec-audit [flags]` | Runs `./spec audit` and delegates to a fresh read-only review subagent (no external LLM API key required) to verify zero semantic drift before committing, pushing, or opening a PR. |
| `/spec-sync-template [--check]` | Checks and applies reusable upstream template improvements from `openspec/template-sync.json` while preserving project-owned files and stack CI customizations. |

Use `./spec init --force` to overwrite existing skill files with the latest defaults, or `./spec init --no-agent-skills` to skip scaffolding them.

---

## 3. Direct Canonical Spec Edits (Small Changes)

For tiny behavior refinements you can edit `openspec/specs/<capability>/spec.md` directly:
- Validate and commit the spec edit:
  ```bash
  ./spec propose --canonical -m "Clarify greeting edge case"
  ```
  Local `pre-commit` allows spec-only commits with a **WARNING** reminding you to regenerate before pushing.
- Have a coding agent regenerate `src/` and `tests/`, then finalize:
  ```bash
  ./spec finish --agent claude-code
  ```
- `pre-push` and CI fail until the regenerated code/tests and `openspec/spec-lock.json` are committed with `Generated-By: <agent>`.

---

## 4. Bugfix Regeneration (Code-Only Fix)

- **Preferred**: Add the missing edge case as a new `#### Scenario:` in the canonical spec, then regenerate code and run `./spec finish --agent claude-code`.
- **Exception** (when the spec was already unambiguous and the agent simply produced buggy code):
  ```bash
  ./spec finish --agent claude-code \
    --reason "Implementation did not strip whitespace as required by [REQ-001]."
  ```
  This automatically records BOTH trailers:
  ```text
  Generated-By: claude-code
  Spec-Regenerate-Reason: Implementation did not strip whitespace as required by [REQ-001].
  ```
  Both `pre-push` and CI allow code-only diffs when paired with `Generated-By:` and a non-empty `Spec-Regenerate-Reason:`.

---

## 5. Running the Rebuild Test

Periodically verify your specs are truly the source of truth:

1. Remove all generated files (keeping `.gitkeep`):
   ```bash
   ./spec rebuild
   ```
   *(Pass `--yes` to skip the confirmation prompt, or `--dry-run` to preview.)*
2. Ask a fresh agent session (with no prior chat context) to read `AGENTS.md`, `openspec/config.yaml`, and `openspec/specs/`, then regenerate all declared `@generate` and `@test` targets.
3. Verify without committing:
   ```bash
   ./spec finish --agent rebuild-check --no-commit
   ```
4. If the agent gets behavior wrong or has to guess, refine the specification until the Rebuild Test passes cleanly.

---

## 6. Multi-Language Test Configuration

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

## 7. Troubleshooting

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
