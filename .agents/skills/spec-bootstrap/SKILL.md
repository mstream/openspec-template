---
name: spec-bootstrap
description: >-
  Configures a freshly cloned Spec-as-Source repository for a target platform and tech stack
  by updating openspec/config.yaml, openspec/spec-policy.json, optional test runner scripts,
  .gitignore, and .github/workflows/spec-guard.yml without modifying src/ or tests/. Use
  when initializing a new project from this template.
argument-hint: "<target platform & tech stack>"
---

# Bootstrap Project Tech Stack

Configure this repository for a target platform and tech stack so specs, local checks, and CI know how to build and verify the project.

## Guardrails
- Do NOT create or edit anything under `src/`, `tests/`, `openspec/specs/`, or `openspec/spec-lock.json`.
- Do NOT disable or weaken enforcement flags in `openspec/spec-policy.json` (only update `test_command` and, if strictly required, `binary_extensions_skip_header`).
- Do NOT modify `openspec/schemas/spec-as-source/schema.yaml` or remove OpenSpec / `spec_guard.py` CI gates.
- Keep `openspec/template-sync.json` intact so future upstream template improvements can be synced with `/spec-sync-template` without overwriting bootstrapped stack files.
- Do NOT pass `--no-verify` to `git commit` or `git push`.
- Ensure the configured `test_command` (or optional wrapper script) exits `0` cleanly with an informative skip message when no build manifest or project files exist yet, so `./spec check` and CI pass immediately before the first feature is implemented.

## Steps

1. **Inspect current repository configuration**:
   - Read `AGENTS.md`, `openspec/config.yaml`, `openspec/spec-policy.json`, `.gitignore`, `.github/workflows/spec-guard.yml`, and `scripts/run-tests.sh`.
   - If a stack appears to be configured already (`Target platform & tech stack:` present in `openspec/config.yaml` or a non-empty `test_command` in `openspec/spec-policy.json`), confirm with the user before overwriting any existing setup.

2. **Clarify missing stack details**:
   - Ask concise clarifying questions for anything the user did not specify:
     - Target platform and runtime
     - Primary `<language>` and version constraints
     - Core `<framework>` choices and architectural conventions
     - Testing framework and `<test-command>`
     - Build/project layout wired to `src/` and `tests/`
     - CI runner OS if something other than `ubuntu-latest` is required

3. **Configure the five stack touchpoints**:
   - **`openspec/config.yaml`**: Add a `Target platform & tech stack:` block inside `context:` describing the platform, `<language>`, `<framework>`, testing framework, build layout wired to `src/` and `tests/`, and the native comment syntax for:
     `GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY`
     Preserve all existing invariants, rules, and operations verbatim.
   - **`openspec/spec-policy.json`**: Set `"test_command"` to the project's test command (or `"./scripts/run-<stack>-tests.sh"` when using a wrapper script). Leave all guard flags enabled.
   - **Optional `scripts/run-<stack>-tests.sh`**: Only create an executable wrapper script (`chmod +x`) when SDK/environment detection or graceful empty-repo skipping is needed.
   - **`.gitignore`**: Append build output, dependency cache, and IDE ignore entries for the chosen `<stack>` without duplicating existing patterns.
   - **`.github/workflows/spec-guard.yml`**: Update `runs-on:` if needed and add any required toolchain setup step while preserving all existing OpenSpec validation, `spec_guard.py`, and `./scripts/run-tests.sh` steps.

4. **Verify end-to-end**:
   - Run:
     ```bash
     ./spec check
     ```
   - Confirm strict validation, zero drift, guard unit tests, and the configured `test_command` all pass. Fix any issues and re-run until green.

5. **Summarize and hand back**:
   - List every modified or created file and the exact stack configuration applied.
   - Remind the user they can commit these repository-config edits normally (no `SPEC_AGENT` required since `src/` and `tests/` are untouched).
   - Point them to `/spec-draft <change-id>` to draft their first feature specification.
