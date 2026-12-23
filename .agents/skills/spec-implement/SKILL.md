---
name: spec-implement
description: >-
  Implements an approved OpenSpec change or canonical spec update by syncing canonical specs,
  generating declared code and tests under src/ and tests/, archiving the change,
  locking, verifying zero drift, and committing with provenance. Use when the user asks to
  implement or apply an approved spec.
argument-hint: "[change-id]"
---

# Implement Approved OpenSpec Change

Execute the approved specification strictly under the Spec-as-Source contract in `AGENTS.md`.

## Guardrails
- Only create or edit files declared under `### Targets` (`@generate` under `src/`, `@test` under `tests/`).
- Every generated non-binary file in `src/` and `tests/` MUST contain the exact marker within its first 20 lines, using the target language's native comment syntax (see `AGENTS.md` and `openspec/config.yaml`):
  ```text
  GENERATED FROM SPEC: openspec/specs/<capability>/spec.md — DO NOT EDIT MANUALLY
  ```
- Every `[REQ-XXX]` in each canonical spec MUST appear in at least one linked `@test` file.
- NEVER hand-edit `openspec/spec-lock.json`.
- NEVER pass `--no-verify` to `git commit` or `git push`.
- Do NOT silently change intended behavior in a spec; stop and ask if the spec is ambiguous or contradictory.

## Steps

1. **Verify readiness**:
   - Run `./spec status` and read `AGENTS.md` and `openspec/config.yaml`.
   - Identify the target active change under `openspec/changes/<change-id>/` (or updated canonical spec under `openspec/specs/`).
   - If an active change still has uncommitted edits or `TBD`/`TODO` placeholders, stop and ask the user to review and run `./spec propose` first.

2. **Sync canonical specs**:
   - Merge delta requirements into `openspec/specs/<capability>/spec.md`.
   - Ensure each canonical spec uses ONLY `## Purpose` (with `### Targets` listing `@generate` and `@test` paths) and `## Requirements` as level-2 (`##`) headings.

3. **Generate implementation and tests**:
   - Follow the target platform, language, architecture, and testing conventions in `openspec/config.yaml`.
   - Generate or update ONLY the declared `@generate` files under `src/` and `@test` files under `tests/`.
   - Include the exact `GENERATED FROM SPEC:` header comment in the first 20 lines of every generated file.
   - Reference every `[REQ-XXX]` ID in its owning `@test` file(s) (e.g., in test names, docstrings, or comments directly on the verifying test).

4. **Mandatory semantic audit (before finishing)**:
   - Run `openspec validate --all --strict` (if installed) to finalize all canonical spec wording first so no edits happen after auditing.
   - You **MUST** run `/spec-audit` (via `./spec audit` and a fresh read-only review subagent — no external LLM API key required) against every changed canonical spec and its declared `@generate` / `@test` files.
   - Verify exact numeric values, signs (`+` vs `-`), units, thresholds, boundary inequalities (`<` vs `<=`), strict test tolerances, direct verifying assertions inside the owning spec's declared `@test` file(s) for every `#### Scenario:` clause and error/edge case, and zero contradictions or unrequested behavior.
   - Resolve every finding and re-run `/spec-audit` until the fresh review subagent returns `PASS`. Never finish, commit, push, or open a PR with an unresolved `FAIL`.
   - In CI or API-key environments (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY`), `--semantic` remains optionally available for automated LLM auditing.

5. **Archive, lock, verify, test, and commit**:
   - Run:
     ```bash
     ./spec finish [change-id] --agent antigravity
     ```
     (Pass `--semantic` to additionally run the optional API-key LLM semantic drift audit before committing, `--no-commit` if the user explicitly asked not to commit, or `--reason "<explanation>"` for a pure bugfix regeneration where the canonical spec was already exact and unambiguous.)
   - Fix any strict validation, drift, header, traceability, semantic audit, or test failures and re-run until green.

6. **Summarize results**:
   - Report the archived change ID (if any), generated/updated files, verified `[REQ-XXX]` IDs, semantic audit verdict (`PASS`), test suite outcome, and remind the user the next step is `./spec push`.
