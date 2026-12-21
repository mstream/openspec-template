---
name: spec-draft
description: >-
  Drafts OpenSpec change artifacts (proposal.md, delta specs, design.md, and tasks.md)
  under openspec/changes/<change-id>/ without modifying src/ or tests/. Use when the user
  wants to design or draft a new feature specification in this Spec-as-Source repository.
argument-hint: "<change-id> [feature description]"
---

# Draft OpenSpec Change Artifacts

Use this workflow to co-author a complete, Rebuild-Test-ready change proposal with the user **without touching implementation code or tests**.

## Guardrails
- Do NOT create or edit anything under `src/`, `tests/`, `openspec/specs/`, or `openspec/spec-lock.json`.
- Do NOT bypass git hooks (`--no-verify`) or run `./spec finish`.
- Keep all drafted specs aligned with the target platform, language, architecture, and testing conventions defined in `openspec/config.yaml`.

## Steps

1. **Load project context first**:
   - Read `AGENTS.md`, `openspec/config.yaml`, and `openspec/schemas/spec-as-source/schema.yaml`.
   - Inspect existing canonical specs under `openspec/specs/` (if any) to avoid duplicate `[REQ-XXX]` IDs and colliding `@generate` / `@test` target paths.
   - Check active changes under `openspec/changes/` so you do not duplicate an in-flight proposal.

2. **Resolve and scaffold `<change-id>`**:
   - If the user did not supply a `<change-id>`, propose a short kebab-case ID (e.g., `user-greeting`) and confirm before creating a branch.
   - If `openspec/changes/<change-id>/` does not exist yet, run:
     ```bash
     ./spec new <change-id>
     ```
     (Pass `--no-branch` if the user wants to stay on the current branch.)

3. **Clarify before drafting**:
   - Ask concise, focused clarifying questions about ambiguous user-facing behavior, edge cases, error handling, persistence/state, and out-of-scope boundaries before writing the spec files.

4. **Draft all 4 artifacts in order** under `openspec/changes/<change-id>/`:
   - `proposal.md` — Summary, motivation, in/out of scope, affected capabilities, requirement impact, and Rebuild Test impact.
   - `specs/<capability>/spec.md` — Delta specification:
     - Use **ONLY** `## ADDED Requirements`, `## MODIFIED Requirements`, `## REMOVED Requirements`, and `## RENAMED Requirements` as level-2 (`##`) headings.
     - Record target files as HTML comments:
       ```markdown
       <!-- @generate src/<path-to-module> -->
       <!-- @test tests/<path-to-test> -->
       ```
     - Give every requirement a globally unique `[REQ-XXX]` ID, RFC 2119 normative language (`SHALL` or `MUST`), and at least one `#### Scenario:` with both `- **WHEN**` and `- **THEN**`.
   - `design.md` — Exact `@generate` / `@test` target mapping, public interfaces, types, and module contracts (matching `openspec/config.yaml`), data models/invariants, error handling, edge cases, decisions/trade-offs, and Rebuild Test notes.
   - `tasks.md` — Ordered generation and test tasks mapped to `[REQ-XXX]` IDs, ending with archiving, locking, verification, and test gates.

5. **Validate strictly**:
   - Run:
     ```bash
     python3 scripts/spec_guard.py validate --strict
     ```
   - If the `openspec` CLI is installed, also run:
     ```bash
     openspec validate --all --strict
     ```
   - Fix any validation errors and confirm zero `TBD`/`TODO` placeholders remain.

6. **Hand back for review**:
   - Summarize the drafted files, key `[REQ-XXX]` requirements, public interfaces, and any remaining open questions.
   - Remind the user to review the drafts (especially `specs/<capability>/spec.md`) and run `./spec propose` once satisfied.
