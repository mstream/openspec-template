---
name: spec-audit
description: >-
  Runs a mandatory local agent-driven semantic drift audit via ./spec audit and a fresh
  read-only review subagent (no external LLM API key required) before committing, pushing,
  or creating a pull request. Use when verifying generated code and tests against specs.
argument-hint: "[--base-ref <ref> | --committed | --working-tree]"
---

# Local Agent-Driven Semantic Drift Audit

Verify that every changed canonical specification and its linked `@generate` and `@test` files are semantically aligned — using a **fresh read-only review subagent** so no external LLM API key is required locally.

## Guardrails
- Do NOT edit files inside the review subagent; the review subagent MUST run read-only with zero prior implementation context.
- Do NOT skip or weaken any finding; every `FAIL` finding MUST be resolved before committing, pushing, or opening a pull request.
- Do NOT rely on indirect coverage in another capability's tests — every `#### Scenario:` clause must be asserted directly in the owning spec's declared `@test` file(s).
- Do NOT pass `--no-verify` to `git commit` or `git push`.

## Steps

1. **Validate specs and collect audit scope**:
   - Run:
     ```bash
     ./spec audit [flags]
     ```
     This runs `spec_guard.py validate --strict` and `openspec validate --all --strict` (when installed) first, so all spec wording is finalized before auditing, and lists the changed canonical specs with their `@generate` and `@test` files.
   - If validation fails, fix the spec errors first and re-run `./spec audit`.
   - If `./spec audit` reports no changed canonical specs or linked generated files, report `PASS` (nothing to audit) and stop.

2. **Generate the self-contained audit prompt**:
   - Run `./spec audit [flags] --prompt` (or `./spec audit [flags] --output <scratch-file>` for large diffs) to build the exact review prompt containing the strict JSON rubric, git diff, canonical specs, and target file contents.

3. **Launch a fresh read-only review subagent**:
   - Start a fresh read-only review subagent with zero prior implementation context.
   - Provide the full audit prompt from step 2 and instruct the subagent to read any truncated spec, `@generate`, or `@test` files directly from disk.
   - Instruct the subagent to return **strict JSON only** matching:
     ```json
     {
       "status": "PASS" | "FAIL",
       "summary": "Concise 1-3 sentence verdict.",
       "missing_requirements": ["[REQ-XXX] ..."],
       "contradictions": ["[REQ-XXX] ..."],
       "unrequested_behavior": ["..."]
     }
     ```

4. **Check every audit criterion**:
   - Exact numeric values, signs (`+` vs `-`), units, thresholds, and boundary inequalities (`<` vs `<=`).
   - Test tolerances match the spec strictly (never looser than specified).
   - Every `#### Scenario:` clause, edge case, and invalid/error input has a **direct verifying assertion in the owning spec's declared `@test` file(s)**.
   - Zero wording contradictions (including after spec edits or length compressions), zero unrequested behavior, and zero leftover removed APIs.

5. **Loop until `PASS`**:
   - If status is `FAIL`, fix the spec or regenerate the affected code/tests, re-run `./spec check` (and `openspec validate --all --strict` if installed), and repeat steps 1–4 with a **new** fresh read-only review subagent until it returns `PASS`.
   - Report the final JSON verdict (`PASS` or `FAIL`) and specs audited clearly to the user.
