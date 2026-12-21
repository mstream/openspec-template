---
name: spec-refine
description: >-
  Refines an existing canonical specification under openspec/specs/<capability>/spec.md for
  small, focused behavior updates without editing src/, tests/, or spec-lock.json. Use when
  the user wants to tweak or clarify an existing canonical spec directly.
argument-hint: "<capability> [requested change]"
---

# Refine Canonical Specification

Make a small, targeted update to an existing canonical specification under `openspec/specs/`.

## Guardrails
- Do NOT edit `src/`, `tests/`, or `openspec/spec-lock.json`.
- Do NOT bypass git hooks (`--no-verify`).
- If the change is large, introduces a new capability, or spans multiple capabilities, recommend using `/spec-draft` instead.

## Steps

1. **Locate and read context**:
   - Read `AGENTS.md` and `openspec/config.yaml`.
   - Read `openspec/specs/<capability>/spec.md`.
   - If `<capability>` was omitted or does not exist, list available capabilities under `openspec/specs/` and ask which one to refine (or suggest `/spec-draft` for a new capability).

2. **Assess scope & clarify edge cases**:
   - Confirm the update is small enough for a direct canonical spec edit.
   - Ask concise clarifying questions for any ambiguous behavior, boundary conditions, or impact on existing `[REQ-XXX]` IDs.

3. **Update the canonical spec**:
   - Edit `openspec/specs/<capability>/spec.md`.
   - Keep ONLY `## Purpose` (with `### Targets`) and `## Requirements` as level-2 (`##`) headings.
   - Ensure every requirement keeps a globally unique `[REQ-XXX]` ID, uses `SHALL` or `MUST`, and includes testable `#### Scenario:` entries with `- **WHEN**` and `- **THEN**`.
   - Keep `@generate` (`src/`) and `@test` (`tests/`) target paths accurate and non-overlapping with other specs.

4. **Validate strictly**:
   - Run:
     ```bash
     python3 scripts/spec_guard.py validate --strict
     ```
   - If the `openspec` CLI is installed, also run:
     ```bash
     openspec validate --all --strict
     ```
   - Fix any validation errors before finishing.

5. **Hand back to the user**:
   - Summarize the diff and affected `[REQ-XXX]` IDs.
   - Tell the user to commit the spec change with:
     ```bash
     ./spec propose --canonical -m "<concise message>"
     ```
   - Remind them that code/tests must be regenerated via `/spec-implement` before pushing.
