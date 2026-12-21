---
name: spec-review
description: >-
  Audits an active OpenSpec change or canonical specification for strict format compliance,
  traceability, ambiguity, missing edge cases, and Rebuild Test readiness. Use when the user
  asks to review or critique a spec before proposing or implementing it.
argument-hint: "[change-id or capability]"
---

# Review OpenSpec Specification

Audit the target specification for correctness, completeness, and Rebuild Test readiness. **Do not edit any files unless the user explicitly asks you to apply fixes.**

## Steps

1. **Identify the target**:
   - If the user passed a `<change-id>` matching `openspec/changes/<change-id>/`, review that active change (all 4 artifacts if present).
   - If the user passed a `<capability>` matching `openspec/specs/<capability>/spec.md`, review that canonical spec.
   - If omitted, check `./spec status` and review the single active change (or ask which change/capability to review if multiple exist).

2. **Load context and run deterministic validation**:
   - Read `AGENTS.md`, `openspec/config.yaml`, and all relevant spec/change files.
   - Run:
     ```bash
     python3 scripts/spec_guard.py validate --strict
     ```
   - If `openspec` is installed, also run:
     ```bash
     openspec validate --all --strict
     ```

3. **Check Spec-as-Source invariants & quality**:
   - **Heading rules**:
     - Canonical specs use ONLY `## Purpose` (with `### Targets`) and `## Requirements`.
     - Delta specs use ONLY `## ADDED/MODIFIED/REMOVED/RENAMED Requirements` and HTML comments for `@generate`/`@test`.
   - **Uniqueness & targets**: No duplicate `[REQ-XXX]` IDs across all specs; no overlapping `@generate` (`src/`) or `@test` (`tests/`) targets; target paths fit the repository layout and tech stack defined in `openspec/config.yaml`.
   - **Testability**: Every requirement uses `SHALL` or `MUST` and has observable `WHEN`/`THEN` scenarios covering happy paths, boundary values, and error cases.
   - **Rebuild Test readiness**: Could a fresh agent regenerate functionally equivalent code and tests solely from this spec without guessing? Flag vague terms ("fast", "gracefully", "properly", "appropriate"), unspecified types/signatures, unstated error behavior, or hidden assumptions.

4. **Report findings by severity**:
   - Group findings under:
     - **Blocking** (validation failures, duplicate IDs, missing targets/scenarios, untestable rules)
     - **Ambiguity** (underspecified behavior, missing edge cases, Rebuild Test gaps)
     - **Suggestion** (clarity, naming, decomposition improvements)
   - Cite exact file paths and line numbers (or requirement IDs) and propose concrete replacement wording for each issue.
