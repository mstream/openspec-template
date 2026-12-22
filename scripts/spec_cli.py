#!/usr/bin/env python3
"""Simplified workflow CLI orchestrating git, OpenSpec, spec_guard, and tests."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import spec_guard  # noqa: E402

CHANGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_BRANCHES = frozenset({"main", "master"})

AGENT_SKILLS: dict[str, str] = {
    "spec-bootstrap": """---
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
""",
    "spec-draft": """---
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
""",
    "spec-review": """---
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
""",
    "spec-implement": """---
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

4. **Semantic self-audit (before finishing)**:
   - Perform an independent line-by-line audit (ideally via a fresh read-only review pass or subagent to avoid confirmation bias) comparing every added or modified canonical spec requirement and `#### Scenario:` against `src/` and `tests/`:
     - Verify exact numeric values, signs (`+` vs `-`), units, and boundary inequalities (`<` vs `<=`).
     - Verify test tolerances match the spec strictly (never looser than specified).
     - Verify every scenario clause, edge case, and invalid/error input named in the spec has an explicit verifying assertion in the linked `@test` file(s).
     - Verify no contradictions, unrequested behavior, or leftover removed APIs remain.
   - If an LLM API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY`) is configured locally, run `./spec finish [change-id] --agent antigravity --semantic` (or `./spec check --semantic` after committing) to catch semantic drift before pushing.

5. **Archive, lock, verify, test, and commit**:
   - Run:
     ```bash
     ./spec finish [change-id] --agent antigravity
     ```
     (Pass `--semantic` to run the local LLM semantic drift audit before committing, `--no-commit` if the user explicitly asked not to commit, or `--reason "<explanation>"` for a pure bugfix regeneration where the canonical spec was already exact and unambiguous.)
   - Fix any strict validation, drift, header, traceability, semantic audit, or test failures and re-run until green.

6. **Summarize results**:
   - Report the archived change ID (if any), generated/updated files, verified `[REQ-XXX]` IDs, test suite outcome, and remind the user the next step is `./spec push`.
""",
    "spec-refine": """---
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
""",
}


def _fmt_cmd(cmd: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in cmd)


def _resolve_root(raw_root: str | None) -> Path:
    if raw_root:
        return Path(raw_root).resolve()
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return Path.cwd().resolve()


def _run_cmd(
    root: Path,
    cmd: list[str],
    *,
    dry_run: bool = False,
    env: dict[str, str] | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    if dry_run:
        print(f"[dry-run] {_fmt_cmd(cmd)}")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(root),
        text=True,
        capture_output=capture,
        env=merged_env,
        check=False,
    )


def _get_branch_name(root: Path) -> str:
    proc = spec_guard.run_git(root, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    if proc.returncode != 0:
        return "(unknown)"
    return proc.stdout.strip() or "(unknown)"


def _get_dirty_paths(root: Path) -> list[str]:
    """Return sorted repo-relative paths that are modified, staged, deleted, or untracked."""
    proc = spec_guard.run_git(root, "status", "--porcelain=v1", "-z", "-uall", check=False)
    if proc.returncode != 0:
        return []
    entries = proc.stdout.split("\0")
    paths: set[str] = set()
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry or len(entry) < 4:
            continue
        status_xy = entry[:2]
        rel = spec_guard.normalize_rel_path(entry[3:])
        if rel:
            paths.add(rel)
        if status_xy[0] in ("R", "C") or status_xy[1] in ("R", "C"):
            if i < len(entries):
                old_rel = spec_guard.normalize_rel_path(entries[i])
                if old_rel:
                    paths.add(old_rel)
                i += 1
    return sorted(paths)


def _get_unpushed_info(root: Path, branch: str) -> tuple[bool, str]:
    """Return (has_unpushed, description) for the current branch."""
    if branch in ("HEAD", "(unknown)"):
        return False, ""
    upstream_proc = spec_guard.run_git(
        root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False
    )
    if upstream_proc.returncode == 0 and upstream_proc.stdout.strip():
        upstream = upstream_proc.stdout.strip()
        ahead_proc = spec_guard.run_git(
            root, "rev-list", "--count", f"{upstream}..HEAD", check=False
        )
        if ahead_proc.returncode == 0:
            try:
                ahead = int(ahead_proc.stdout.strip())
            except ValueError:
                ahead = 0
            if ahead > 0:
                return True, f"{ahead} commit(s) ahead of {upstream}"
        return False, ""

    # No upstream tracking branch configured.
    if branch not in DEFAULT_BRANCHES:
        return True, f"no upstream configured for branch `{branch}`"
    return False, ""


def _has_openspec_items(root: Path, policy: spec_guard.Policy) -> bool:
    spec_root = root / policy.spec_dir
    if spec_root.is_dir() and any(p.is_file() for p in spec_root.rglob("*.md")):
        return True
    for change_dir in spec_guard.discover_active_change_dirs(root, policy):
        if any(p.is_file() for p in change_dir.rglob("*.md")):
            return True
    return False


def _run_openspec_validate(root: Path, policy: spec_guard.Policy, *, dry_run: bool = False) -> int:
    openspec_bin = shutil.which("openspec")
    if not openspec_bin:
        print("Note: `openspec` CLI not found — skipping `openspec validate --all --strict`.")
        return 0
    if not _has_openspec_items(root, policy):
        print("Note: No canonical specs or active changes yet — skipping `openspec validate --all --strict`.")
        return 0
    res = _run_cmd(root, [openspec_bin, "validate", "--all", "--strict"], dry_run=dry_run)
    return res.returncode


def _run_guard(
    root: Path,
    args: list[str],
    *,
    dry_run: bool = False,
) -> int:
    cmd = [sys.executable, str(root / "scripts" / "spec_guard.py"), "--root", str(root), *args]
    res = _run_cmd(root, cmd, dry_run=dry_run)
    return res.returncode


def _run_tests(root: Path, *, dry_run: bool = False) -> int:
    script = root / "scripts" / "run-tests.sh"
    if not script.is_file():
        print("ERROR: scripts/run-tests.sh not found.", file=sys.stderr)
        return 1
    res = _run_cmd(root, [str(script)], dry_run=dry_run)
    return res.returncode


def _has_semantic_audit_key() -> bool:
    return any(
        os.environ.get(name, "").strip()
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")
    )


def _resolve_semantic_base_ref(root: Path, explicit_base: str, *, working_tree: bool) -> str:
    if explicit_base.strip():
        return explicit_base.strip()
    head_proc = spec_guard.run_git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False)
    head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else ""
    for candidate in ("origin/main", "origin/master", "main", "master"):
        ref_proc = spec_guard.run_git(root, "rev-parse", "--verify", "--quiet", candidate, check=False)
        if ref_proc.returncode != 0:
            continue
        mb_proc = spec_guard.run_git(root, "merge-base", candidate, "HEAD", check=False)
        if mb_proc.returncode == 0 and mb_proc.stdout.strip():
            mb = mb_proc.stdout.strip()
            if working_tree or mb != head_sha:
                return mb
    return ""


def _run_semantic_audit(
    root: Path,
    *,
    base_ref: str = "",
    working_tree: bool = False,
    require_key: bool = False,
    dry_run: bool = False,
) -> int:
    audit_script = root / "scripts" / "semantic_audit.py"
    if not audit_script.is_file():
        if require_key:
            print("ERROR: scripts/semantic_audit.py not found.", file=sys.stderr)
            return 1
        return 0
    resolved_base = _resolve_semantic_base_ref(root, base_ref, working_tree=working_tree)
    cmd = [sys.executable, str(audit_script), "--root", str(root)]
    if resolved_base:
        cmd.extend(["--base-ref", resolved_base])
    if working_tree:
        cmd.append("--working-tree")
    else:
        cmd.extend(["--head-ref", "HEAD"])
    if require_key:
        cmd.append("--require-key")
    res = _run_cmd(root, cmd, dry_run=dry_run)
    return res.returncode


def _resolve_active_change(
    root: Path,
    policy: spec_guard.Policy,
    requested_name: str | None,
    *,
    required: bool,
) -> tuple[Path | None, str | None]:
    active = spec_guard.discover_active_change_dirs(root, policy)
    if requested_name:
        target = root / policy.changes_dir / requested_name
        if not target.is_dir():
            return None, f"Active change `{requested_name}` not found under `{policy.changes_dir}/`."
        if target.name == "archive" or target.resolve() == (root / policy.archive_dir).resolve():
            return None, f"`{requested_name}` is the archive directory, not an active change."
        return target, None

    if len(active) == 1:
        return active[0], None
    if len(active) > 1:
        names = ", ".join(c.name for c in active)
        return None, (
            f"Multiple active changes found ({names}). "
            "Specify which change ID to use."
        )
    if required:
        return None, f"No active changes found under `{policy.changes_dir}/`."
    return None, None


def _delta_capabilities(change_dir: Path) -> list[Path]:
    specs_dir = change_dir / "specs"
    if not specs_dir.is_dir():
        return []
    caps: list[Path] = []
    for spec_file in sorted(specs_dir.rglob("spec.md")):
        if spec_file.is_file():
            caps.append(spec_file.parent.relative_to(specs_dir))
    return caps


def _archive_destination(archive_root: Path, change_name: str) -> Path:
    dest = archive_root / change_name
    if not dest.exists():
        return dest
    dated = f"{date.today().isoformat()}-{change_name}"
    dest = archive_root / dated
    if not dest.exists():
        return dest
    idx = 2
    while (archive_root / f"{dated}-{idx}").exists():
        idx += 1
    return archive_root / f"{dated}-{idx}"


def _move_change_to_archive(
    root: Path,
    policy: spec_guard.Policy,
    change_dir: Path,
    *,
    dry_run: bool = False,
) -> Path:
    archive_root = root / policy.archive_dir
    dest = _archive_destination(archive_root, change_dir.name)
    rel_src = spec_guard.normalize_rel_path(change_dir.relative_to(root).as_posix())
    rel_dst = spec_guard.normalize_rel_path(dest.relative_to(root).as_posix())
    if dry_run:
        print(f"[dry-run] mv {shlex.quote(rel_src)} {shlex.quote(rel_dst)}")
        return dest
    archive_root.mkdir(parents=True, exist_ok=True)
    shutil.move(str(change_dir), str(dest))
    print(f"Archived `{rel_src}` -> `{rel_dst}`.")
    return dest


def _archive_change(
    root: Path,
    policy: spec_guard.Policy,
    change_dir: Path,
    *,
    dry_run: bool = False,
) -> int:
    caps = _delta_capabilities(change_dir)
    missing_canonical = [
        spec_guard.normalize_rel_path((Path(policy.spec_dir) / cap / "spec.md").as_posix())
        for cap in caps
        if not (root / policy.spec_dir / cap / "spec.md").is_file()
    ]
    all_canonical_exist = not missing_canonical

    openspec_bin = shutil.which("openspec")
    if openspec_bin:
        cmd = [openspec_bin, "archive", change_dir.name, "--yes"]
        if all_canonical_exist:
            cmd.append("--skip-specs")
        res = _run_cmd(root, cmd, dry_run=dry_run)
        if res.returncode == 0:
            return 0
        if all_canonical_exist:
            print(
                f"Note: `openspec archive` returned {res.returncode}; "
                "all canonical specs exist, moving change folder to archive."
            )
            _move_change_to_archive(root, policy, change_dir, dry_run=dry_run)
            return 0
        return res.returncode

    if not all_canonical_exist:
        print(
            "ERROR: Cannot archive automatically without the `openspec` CLI because "
            "canonical spec(s) do not exist yet:",
            file=sys.stderr,
        )
        for rel in missing_canonical:
            print(f"  - {rel}", file=sys.stderr)
        print(
            "Create/update those canonical spec(s) first (or install `@fission-ai/openspec`), "
            "then re-run `./spec finish`.",
            file=sys.stderr,
        )
        return 1

    _move_change_to_archive(root, policy, change_dir, dry_run=dry_run)
    return 0


def _compute_next_step(
    *,
    hooks_path: str,
    dirty_paths: list[str],
    active_changes: list[Path],
    policy: spec_guard.Policy,
    has_drift: bool,
    has_unpushed: bool,
) -> str:
    if hooks_path != ".githooks":
        return "./spec init"

    # Check uncommitted/untracked edits inside active change folders.
    dirty_changes: list[str] = []
    for change_dir in active_changes:
        prefix = f"{policy.changes_dir}/{change_dir.name}"
        if any(spec_guard.is_under_dir(p, prefix) for p in dirty_paths):
            dirty_changes.append(change_dir.name)
    if dirty_changes:
        target = dirty_changes[0]
        return f"./spec propose {target}"

    dirty_managed = [p for p in dirty_paths if spec_guard.is_managed_path(p, policy)]
    if active_changes and dirty_managed:
        return f"./spec finish {active_changes[0].name} --agent <agent-name>"

    if active_changes:
        cid = active_changes[0].name
        return (
            f"Point your coding agent at `{policy.changes_dir}/{cid}/`, "
            f"then run: ./spec finish {cid} --agent <agent-name>"
        )

    dirty_specs = [p for p in dirty_paths if spec_guard.is_under_dir(p, policy.spec_dir)]
    if dirty_specs:
        return (
            "./spec propose --canonical  "
            "(or have your coding agent regenerate and run: ./spec finish --agent <agent-name>)"
        )

    if has_drift or dirty_managed:
        return "Have your coding agent regenerate from spec, then run: ./spec finish --agent <agent-name>"

    if has_unpushed:
        return "./spec push"

    return "Everything is in sync. Start a new feature with: ./spec new <change-id>"


def _scaffold_agent_skills(
    root: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
) -> tuple[list[str], list[str]]:
    """Scaffold Antigravity workspace skills under .agents/skills/<name>/SKILL.md."""
    written: list[str] = []
    skipped: list[str] = []
    for skill_name, content in AGENT_SKILLS.items():
        skill_path = root / ".agents" / "skills" / skill_name / "SKILL.md"
        rel_path = spec_guard.normalize_rel_path(skill_path.relative_to(root).as_posix())
        if skill_path.exists() and not force:
            skipped.append(rel_path)
            continue
        if dry_run:
            print(f"[dry-run] write {shlex.quote(rel_path)}")
            written.append(rel_path)
            continue
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(content.strip() + "\n", encoding="utf-8")
        written.append(rel_path)
    return written, skipped


def cmd_init(root: Path, args: argparse.Namespace) -> int:
    script = root / "scripts" / "setup.sh"
    if not script.is_file():
        print("ERROR: scripts/setup.sh not found.", file=sys.stderr)
        return 1
    res = _run_cmd(root, [str(script)], dry_run=args.dry_run)
    if res.returncode != 0:
        return res.returncode

    if not getattr(args, "no_agent_skills", False):
        force = bool(getattr(args, "force", False))
        written, skipped = _scaffold_agent_skills(root, force=force, dry_run=args.dry_run)
        print("")
        print("Antigravity workspace skills (.agents/skills/):")
        if written:
            action = "Would write" if args.dry_run else "Wrote"
            for rel in written:
                print(f"  - {action}: {rel}")
        if skipped:
            for rel in skipped:
                print(f"  - Kept existing: {rel} (use --force to overwrite)")
        slash_cmds = ", ".join(f"/{name}" for name in AGENT_SKILLS)
        print(f"Available slash commands: {slash_cmds}")
    return 0


def cmd_status(root: Path, _args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    result = spec_guard.validate_all(root, policy)
    lock_data, lock_errors = spec_guard.load_lockfile(root, policy)
    active_changes = spec_guard.discover_active_change_dirs(root, policy)
    dirty_paths = _get_dirty_paths(root)
    branch = _get_branch_name(root)
    has_unpushed, unpushed_desc = _get_unpushed_info(root, branch)

    hooks_proc = spec_guard.run_git(root, "config", "--get", "core.hooksPath", check=False)
    hooks_path = hooks_proc.stdout.strip() if hooks_proc.returncode == 0 else "(not configured)"

    code_count = 0
    test_count = 0
    drift_status = "OK"
    has_drift = False
    if lock_errors:
        drift_status = "MISSING/INVALID LOCKFILE"
        has_drift = True
    elif lock_data is not None:
        specs_map = lock_data.get("specs", {})
        if isinstance(specs_map, dict):
            code_count = sum(
                len(v.get("code", {})) for v in specs_map.values() if isinstance(v, dict)
            )
            test_count = sum(
                len(v.get("tests", {})) for v in specs_map.values() if isinstance(v, dict)
            )
        artifact_errs, current_specs = spec_guard.build_artifact_checks(root, result.specs, policy)
        code_drift, spec_stale = spec_guard.compare_with_lockfile(lock_data, current_specs, policy)
        issue_count = len(result.errors) + len(artifact_errs) + len(code_drift) + len(spec_stale)
        if issue_count:
            drift_status = f"DRIFT ({issue_count} issue(s))"
            has_drift = True

    active_label = (
        f"{len(active_changes)} ({', '.join(c.name for c in active_changes)})"
        if active_changes
        else "0"
    )
    dirty_label = f"{len(dirty_paths)} file(s)" if dirty_paths else "clean"
    if has_unpushed and unpushed_desc:
        branch_label = f"{branch} ({unpushed_desc})"
    else:
        branch_label = branch

    next_step = _compute_next_step(
        hooks_path=hooks_path,
        dirty_paths=dirty_paths,
        active_changes=active_changes,
        policy=policy,
        has_drift=has_drift,
        has_unpushed=has_unpushed,
    )

    print("Spec-as-Source Status")
    print(f"  Branch          : {branch_label}")
    print(f"  Working tree    : {dirty_label}")
    print(f"  Canonical specs : {len(result.specs)}")
    print(f"  Locked code     : {code_count} file(s)")
    print(f"  Locked tests    : {test_count} file(s)")
    print(f"  Active changes  : {active_label}")
    print(f"  Git hooksPath   : {hooks_path}")
    print(f"  Sync status     : {drift_status}")
    print("")
    print(f"Next step: {next_step}")
    return 0


def _scaffold_change_fallback(
    root: Path,
    policy: spec_guard.Policy,
    change_name: str,
    *,
    dry_run: bool = False,
) -> int:
    change_dir = root / policy.changes_dir / change_name
    templates_dir = root / "openspec" / "schemas" / "spec-as-source" / "templates"
    if dry_run:
        print(f"[dry-run] mkdir -p {shlex.quote(str(change_dir / 'specs'))}")
        for name in ("proposal.md", "design.md", "tasks.md"):
            print(
                f"[dry-run] cp {shlex.quote(str(templates_dir / name))} "
                f"{shlex.quote(str(change_dir / name))}"
            )
        return 0

    (change_dir / "specs").mkdir(parents=True, exist_ok=True)
    for name in ("proposal.md", "design.md", "tasks.md"):
        src = templates_dir / name
        dst = change_dir / name
        if src.is_file() and not dst.exists():
            shutil.copy2(src, dst)
        elif not dst.exists():
            dst.write_text(f"# {name.removesuffix('.md').title()}: {change_name}\n", encoding="utf-8")
    print(f"Scaffolded `{policy.changes_dir}/{change_name}/` from templates (openspec CLI not installed).")
    return 0


def cmd_new(root: Path, args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    name = args.name.strip()
    if not CHANGE_NAME_RE.match(name) or name == "archive":
        print(
            f"ERROR: invalid change name `{name}` (use lowercase letters, digits, '.', '_', or '-').",
            file=sys.stderr,
        )
        return 1

    change_dir = root / policy.changes_dir / name
    if change_dir.exists():
        print(
            f"ERROR: change `{policy.changes_dir}/{name}` already exists.",
            file=sys.stderr,
        )
        return 1

    current_branch = _get_branch_name(root)
    if not args.no_branch:
        target_branch = args.branch.strip() if args.branch else f"feat/{name}"
        if args.branch or current_branch in DEFAULT_BRANCHES:
            res = _run_cmd(root, ["git", "checkout", "-b", target_branch], dry_run=args.dry_run)
            if res.returncode != 0:
                return res.returncode
        else:
            print(f"Staying on current branch `{current_branch}` (pass `--branch <name>` to branch).")

    openspec_bin = shutil.which("openspec")
    if openspec_bin:
        res = _run_cmd(root, [openspec_bin, "new", "change", name], dry_run=args.dry_run)
        if res.returncode != 0:
            return res.returncode
    else:
        rc = _scaffold_change_fallback(root, policy, name, dry_run=args.dry_run)
        if rc != 0:
            return rc

    print("")
    print(f"Edit the specification artifacts in `{policy.changes_dir}/{name}/`:")
    print(f"  1. {policy.changes_dir}/{name}/proposal.md")
    print(f"  2. {policy.changes_dir}/{name}/specs/<capability>/spec.md")
    print(f"  3. {policy.changes_dir}/{name}/design.md")
    print(f"  4. {policy.changes_dir}/{name}/tasks.md")
    print("")
    print(f"When ready, run: ./spec propose {name}")
    return 0


def cmd_propose(root: Path, args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    change_dir: Path | None = None
    if not args.canonical:
        change_dir, err = _resolve_active_change(root, policy, args.name, required=True)
        if err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 1

    rc = _run_guard(root, ["validate", "--strict"], dry_run=args.dry_run)
    if rc != 0:
        return rc

    rc = _run_openspec_validate(root, policy, dry_run=args.dry_run)
    if rc != 0:
        return rc

    if args.no_commit:
        return 0

    if args.canonical:
        stage_target = policy.spec_dir
        commit_msg = args.message or "Update canonical specification"
    else:
        assert change_dir is not None
        stage_target = f"{policy.changes_dir}/{change_dir.name}"
        commit_msg = args.message or f"Propose {change_dir.name} specification"

    res = _run_cmd(root, ["git", "add", "--", stage_target], dry_run=args.dry_run)
    if res.returncode != 0:
        return res.returncode

    if not args.dry_run:
        diff_proc = spec_guard.run_git(root, "diff", "--cached", "--quiet", check=False)
        if diff_proc.returncode == 0:
            print("Nothing new to commit.")
            return 0

    res = _run_cmd(root, ["git", "commit", "-m", commit_msg], dry_run=args.dry_run)
    if res.returncode != 0:
        return res.returncode

    if args.canonical:
        print("Canonical spec committed. Remember to regenerate code/tests and run `./spec finish --agent <id>` before pushing.")
    else:
        assert change_dir is not None
        print(f"Proposal committed. Next: have your coding agent implement `{change_dir.name}`, then run `./spec finish {change_dir.name} --agent <id>`.")
    return 0


def cmd_finish(root: Path, args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    agent = (args.agent or os.environ.get("SPEC_AGENT", "")).strip()
    if not agent:
        print(
            "ERROR: missing agent identity. Pass `--agent <agent-name>` or export `SPEC_AGENT=<agent-name>`.",
            file=sys.stderr,
        )
        return 1
    if not spec_guard.validate_agent_name(agent, policy):
        print(
            f"ERROR: invalid agent name `{agent}` (must match `{policy.agent_name_pattern}`).",
            file=sys.stderr,
        )
        return 1

    reason: str | None = None
    if args.reason is not None:
        reason = args.reason.strip()
        if not reason:
            print("ERROR: `--reason` must not be empty.", file=sys.stderr)
            return 1

    change_dir, err = _resolve_active_change(root, policy, args.name, required=False)
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 1

    change_id = change_dir.name if change_dir else ""

    # 1. Archive active change if present.
    if change_dir is not None:
        rc = _archive_change(root, policy, change_dir, dry_run=args.dry_run)
        if rc != 0:
            return rc

    # 2. Regenerate lockfile.
    lock_args = ["lock", "--agent", agent]
    if change_id:
        lock_args.extend(["--change-id", change_id])
    rc = _run_guard(root, lock_args, dry_run=args.dry_run)
    if rc != 0:
        return rc

    # 3. Verify strictly (spec_guard + openspec).
    rc = _run_guard(root, ["verify", "--strict"], dry_run=args.dry_run)
    if rc != 0:
        return rc

    rc = _run_openspec_validate(root, policy, dry_run=args.dry_run)
    if rc != 0:
        return rc

    # 4. Run test suite unless skipped.
    if not args.skip_tests:
        rc = _run_tests(root, dry_run=args.dry_run)
        if rc != 0:
            return rc

    # 4b. Optionally run local semantic drift audit before committing.
    if args.semantic:
        rc = _run_semantic_audit(
            root,
            base_ref=args.base_ref,
            working_tree=True,
            require_key=True,
            dry_run=args.dry_run,
        )
        if rc != 0:
            return rc

    # 5. Stage and commit with SPEC_AGENT provenance (never --no-verify).
    if args.no_commit:
        return 0

    stage_paths: list[str] = ["openspec"]
    for d in (*policy.managed_code_dirs, *policy.managed_test_dirs):
        if (root / d).exists():
            stage_paths.append(d)

    res = _run_cmd(root, ["git", "add", "-A", "--", *stage_paths], dry_run=args.dry_run)
    if res.returncode != 0:
        return res.returncode

    if not args.dry_run:
        diff_proc = spec_guard.run_git(root, "diff", "--cached", "--quiet", check=False)
        if diff_proc.returncode == 0:
            print("Nothing new to commit.")
            return 0

    if args.message:
        commit_subject = args.message
    elif change_id:
        commit_subject = f"Implement {change_id} from spec"
    elif reason:
        commit_subject = "Regenerate code from spec"
    else:
        commit_subject = "Update implementation from spec"

    commit_cmd = ["git", "commit", "-m", commit_subject]
    if reason:
        commit_cmd.extend(["-m", f"Spec-Regenerate-Reason: {reason}"])

    res = _run_cmd(root, commit_cmd, dry_run=args.dry_run, env={"SPEC_AGENT": agent})
    if res.returncode != 0:
        return res.returncode

    print("Finished and committed with provenance. Next step: ./spec push")
    return 0


def cmd_check(root: Path, args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    rc = _run_guard(root, ["validate", "--strict"], dry_run=args.dry_run)
    if rc != 0:
        return rc

    rc = _run_openspec_validate(root, policy, dry_run=args.dry_run)
    if rc != 0:
        return rc

    rc = _run_guard(root, ["verify", "--strict"], dry_run=args.dry_run)
    if rc != 0:
        return rc

    if not args.quick:
        rc = _run_tests(root, dry_run=args.dry_run)
        if rc != 0:
            return rc

    if args.semantic:
        rc = _run_semantic_audit(
            root,
            base_ref=args.base_ref,
            working_tree=False,
            require_key=True,
            dry_run=args.dry_run,
        )
        if rc != 0:
            return rc
    elif not args.no_semantic and _has_semantic_audit_key():
        rc = _run_semantic_audit(
            root,
            base_ref=args.base_ref,
            working_tree=False,
            require_key=False,
            dry_run=args.dry_run,
        )
        if rc != 0:
            return rc

    return 0


def cmd_push(root: Path, args: argparse.Namespace) -> int:
    branch = _get_branch_name(root)
    if branch in ("HEAD", "(unknown)"):
        print("ERROR: cannot push from a detached HEAD. Checkout a branch first.", file=sys.stderr)
        return 1

    check_args = argparse.Namespace(
        quick=args.skip_tests,
        semantic=args.semantic,
        no_semantic=args.no_semantic,
        base_ref=args.base_ref,
        dry_run=args.dry_run,
    )
    rc = cmd_check(root, check_args)
    if rc != 0:
        return rc

    res = _run_cmd(root, ["git", "push", "-u", args.remote, branch], dry_run=args.dry_run)
    return res.returncode


def cmd_rebuild(root: Path, args: argparse.Namespace) -> int:
    policy = spec_guard.load_policy(root)
    code_files, test_files = spec_guard.list_managed_files(root, policy)
    targets = code_files + test_files

    if not targets:
        print("No generated files found under managed directories (nothing to remove).")
    else:
        print(f"This will delete {len(targets)} generated file(s) (preserving exempt files like .gitkeep):")
        for rel in targets[:20]:
            print(f"  - {rel}")
        if len(targets) > 20:
            print(f"  ... and {len(targets) - 20} more")

        if args.dry_run:
            print("[dry-run] Would delete the files listed above and remove empty subdirectories.")
        else:
            if not args.yes:
                reply = input("Proceed? [y/N] ").strip().lower()
                if reply not in ("y", "yes"):
                    print("Aborted.")
                    return 0

            for rel in targets:
                path = root / rel
                if path.is_file():
                    path.unlink()

            for base_rel in (*policy.managed_code_dirs, *policy.managed_test_dirs):
                base = root / base_rel
                if not base.is_dir():
                    continue
                for dirpath, dirnames, filenames in os.walk(base, topdown=False):
                    current = Path(dirpath)
                    if current == base:
                        continue
                    if not any(current.iterdir()):
                        current.rmdir()
            print(f"Deleted {len(targets)} generated file(s).")

    print("")
    print("Rebuild Test instructions:")
    print("  1. Start a fresh coding agent session with only AGENTS.md, openspec/config.yaml, and openspec/specs/.")
    print("  2. Ask it to regenerate all declared @generate and @test targets.")
    print("  3. Verify with: ./spec finish --agent rebuild-check --no-commit")
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root",
        default=argparse.SUPPRESS,
        help="Repository root directory (default: git top-level or cwd).",
    )
    common.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Print underlying commands without executing mutating actions.",
    )

    parser = argparse.ArgumentParser(
        prog="spec",
        description="Simplified Spec-as-Source workflow CLI.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Repository root directory (default: git top-level or cwd).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Print underlying commands without executing mutating actions.",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init",
        parents=[common],
        help="Configure git hooks, scaffold Antigravity skills, and inspect repo health.",
    )
    p_init.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing Antigravity skill files under .agents/skills/.",
    )
    p_init.add_argument(
        "--no-agent-skills",
        action="store_true",
        help="Skip scaffolding Antigravity skills under .agents/skills/.",
    )
    p_init.set_defaults(func=cmd_init)

    p_status = sub.add_parser("status", parents=[common], help="Show sync status and suggest the next step.")
    p_status.set_defaults(func=cmd_status)

    p_new = sub.add_parser("new", parents=[common], help="Create a branch and scaffold a new OpenSpec change.")
    p_new.add_argument("name", help="Change ID (e.g. unit-conversion).")
    p_new.add_argument("--no-branch", action="store_true", help="Do not create or switch git branches.")
    p_new.add_argument("--branch", default="", help="Custom git branch name to create.")
    p_new.set_defaults(func=cmd_new)

    p_propose = sub.add_parser("propose", parents=[common], help="Validate and commit a spec proposal or canonical spec edit.")
    p_propose.add_argument("name", nargs="?", default=None, help="Change ID (auto-detected if only one is active).")
    p_propose.add_argument("--canonical", action="store_true", help="Validate and commit edits under openspec/specs/.")
    p_propose.add_argument("-m", "--message", default="", help="Custom commit message.")
    p_propose.add_argument("--no-commit", action="store_true", help="Validate only without staging or committing.")
    p_propose.set_defaults(func=cmd_propose)

    p_finish = sub.add_parser(
        "finish",
        parents=[common],
        help="Archive change, regenerate lockfile, verify strictly, run tests, and commit with provenance.",
    )
    p_finish.add_argument("name", nargs="?", default=None, help="Active change ID (auto-detected if only one exists).")
    p_finish.add_argument("--agent", default="", help="Coding agent identifier (defaults to SPEC_AGENT env var).")
    p_finish.add_argument("-m", "--message", default="", help="Custom commit message.")
    p_finish.add_argument("--reason", default=None, help="Add Spec-Regenerate-Reason trailer for pure bugfix regeneration.")
    p_finish.add_argument("--no-commit", action="store_true", help="Archive, lock, verify, and test without committing.")
    p_finish.add_argument("--skip-tests", action="store_true", help="Skip running ./scripts/run-tests.sh.")
    p_finish.add_argument(
        "--semantic",
        action="store_true",
        help="Run scripts/semantic_audit.py --working-tree --require-key before committing.",
    )
    p_finish.add_argument("--base-ref", default="", help="Base git ref for semantic drift audit.")
    p_finish.set_defaults(func=cmd_finish)

    p_check = sub.add_parser("check", parents=[common], help="Run strict validation, drift checks, and tests.")
    p_check.add_argument("--quick", action="store_true", help="Skip running ./scripts/run-tests.sh.")
    p_check.add_argument(
        "--semantic",
        action="store_true",
        help="Run scripts/semantic_audit.py --require-key (fails if no API key is set).",
    )
    p_check.add_argument(
        "--no-semantic",
        action="store_true",
        help="Skip local semantic drift audit even if an LLM API key is set.",
    )
    p_check.add_argument("--base-ref", default="", help="Base git ref for semantic drift audit.")
    p_check.set_defaults(func=cmd_check)

    p_push = sub.add_parser("push", parents=[common], help="Run checks and push the current branch with upstream tracking.")
    p_push.add_argument("--remote", default="origin", help="Git remote name (default: origin).")
    p_push.add_argument("--skip-tests", action="store_true", help="Skip test suite during pre-push check.")
    p_push.add_argument(
        "--semantic",
        action="store_true",
        help="Require local semantic drift audit before pushing.",
    )
    p_push.add_argument(
        "--no-semantic",
        action="store_true",
        help="Skip local semantic drift audit even if an LLM API key is set.",
    )
    p_push.add_argument("--base-ref", default="", help="Base git ref for semantic drift audit.")
    p_push.set_defaults(func=cmd_push)

    p_rebuild = sub.add_parser("rebuild", parents=[common], help="Remove generated files in src/ and tests/ for the Rebuild Test.")
    p_rebuild.add_argument("--yes", "-y", action="store_true", help="Skip interactive confirmation prompt.")
    p_rebuild.set_defaults(func=cmd_rebuild)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = _resolve_root(args.root)
    try:
        return int(args.func(root, args))
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
