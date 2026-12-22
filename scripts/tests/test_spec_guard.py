#!/usr/bin/env python3
"""Comprehensive unit and git-hook integration tests for Spec-as-Source enforcement."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import semantic_audit  # noqa: E402
import spec_guard  # noqa: E402

ZERO_SHA = "0" * 40

VALID_SPEC = """# Capability: greeting

## Purpose
Generates personalized greeting messages for users across CLI and API callers.

### Targets
- `@generate` `src/greeting.py`
- `@test` `tests/test_greeting.py`

## Requirements

### Requirement: [REQ-001] Format Personalized Greeting
The system SHALL return "Hello, <name>!" after trimming surrounding whitespace.

#### Scenario: Standard name
- **WHEN** `greet(" Ada ")` is called
- **THEN** it returns `"Hello, Ada!"`
"""

VALID_CODE = """# GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
def greet(name: str) -> str:
    return f"Hello, {name.strip()}!"
"""

VALID_TEST = """# GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
from src.greeting import greet


def test_req_001_greeting():
    \"\"\"Verifies [REQ-001].\"\"\"
    assert greet(" Ada ") == "Hello, Ada!"
"""

VALID_DELTA = """<!-- @generate src/farewell.py -->
<!-- @test tests/test_farewell.py -->

## ADDED Requirements

### Requirement: [REQ-010] Format Farewell Message
The system SHALL return "Goodbye, <name>!" for a non-empty name.

#### Scenario: Standard farewell
- **WHEN** `farewell("Ada")` is called
- **THEN** it returns `"Goodbye, Ada!"`
"""


def _copy_template_infra(dst: Path) -> None:
    """Copy OpenSpec config, schema, policy, lockfile, hooks, and scripts into temp repo."""
    for rel in (
        "openspec/config.yaml",
        "openspec/spec-policy.json",
        "openspec/schemas",
        ".githooks",
        "scripts/spec_guard.py",
        "scripts/semantic_audit.py",
        "src/.gitkeep",
        "tests/.gitkeep",
        "openspec/specs/.gitkeep",
        "openspec/changes/.gitkeep",
        "openspec/changes/archive/.gitkeep",
    ):
        src = REPO_ROOT / rel
        target = dst / rel
        if src.is_dir():
            shutil.copytree(src, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)

    # Start temp repos with an empty lockfile regardless of real repo specs.
    (dst / "openspec/spec-lock.json").write_text(
        json.dumps({"schema_version": 1, "specs": {}}, indent=2) + "\n",
        encoding="utf-8",
    )

    for hook in (dst / ".githooks").iterdir():
        hook.chmod(0o755)
    (dst / "scripts/spec_guard.py").chmod(0o755)


def _run(
    cwd: Path,
    cmd: list[str],
    env: dict[str, str] | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    # Clear SPEC_AGENT by default so tests explicitly opt in.
    merged_env.pop("SPEC_AGENT", None)
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        text=True,
        capture_output=True,
        env=merged_env,
        input=stdin,
        check=False,
    )


def _init_git_repo(repo: Path) -> None:
    _copy_template_infra(repo)
    assert _run(repo, ["git", "init", "-b", "main"]).returncode == 0
    assert _run(repo, ["git", "config", "user.name", "Test User"]).returncode == 0
    assert _run(repo, ["git", "config", "user.email", "test@example.com"]).returncode == 0
    assert _run(repo, ["git", "config", "core.hooksPath", ".githooks"]).returncode == 0
    assert _run(repo, ["git", "add", "."]).returncode == 0
    res = _run(repo, ["git", "commit", "-m", "Initial template"])
    assert res.returncode == 0, res.stderr


def _write_file(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _commit_greeting_feature(repo: Path, agent: str = "claude-code") -> str:
    _write_file(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
    _write_file(repo, "src/greeting.py", VALID_CODE)
    _write_file(repo, "tests/test_greeting.py", VALID_TEST)
    lock_res = _run(repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", agent])
    assert lock_res.returncode == 0, lock_res.stderr
    assert _run(repo, ["git", "add", "."]).returncode == 0
    commit_res = _run(
        repo,
        ["git", "commit", "-m", "Implement greeting from spec"],
        env={"SPEC_AGENT": agent},
    )
    assert commit_res.returncode == 0, commit_res.stderr
    return _run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip()


class TestTemplateWorkspace(unittest.TestCase):
    def test_real_template_repo_validates_and_verifies_cleanly(self) -> None:
        self.assertEqual(spec_guard.main(["--root", str(REPO_ROOT), "validate", "--strict"]), 0)
        self.assertEqual(spec_guard.main(["--root", str(REPO_ROOT), "verify", "--strict"]), 0)


class TestSpecValidation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        _copy_template_infra(self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _validate(self) -> subprocess.CompletedProcess[str]:
        return _run(self.repo, ["python3", "scripts/spec_guard.py", "validate", "--strict"])

    def test_valid_canonical_and_delta_spec_pass(self) -> None:
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        _write_file(self.repo, "openspec/changes/add-farewell/specs/farewell/spec.md", VALID_DELTA)
        res = self._validate()
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_missing_purpose_fails(self) -> None:
        bad = VALID_SPEC.replace("## Purpose", "## Summary")
        _write_file(self.repo, "openspec/specs/greeting/spec.md", bad)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unexpected level-2 heading", res.stderr)
        self.assertIn("missing required `## Purpose`", res.stderr)

    def test_tbd_purpose_fails(self) -> None:
        bad = VALID_SPEC.replace(
            "Generates personalized greeting messages for users across CLI and API callers.",
            "TBD description that is definitely long enough.",
        )
        _write_file(self.repo, "openspec/specs/greeting/spec.md", bad)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("placeholder text", res.stderr)

    def test_missing_rfc2119_keyword_fails(self) -> None:
        bad = VALID_SPEC.replace("The system SHALL return", "The system returns")
        _write_file(self.repo, "openspec/specs/greeting/spec.md", bad)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHALL", res.stderr)

    def test_missing_scenario_fails(self) -> None:
        bad = VALID_SPEC.split("#### Scenario:")[0]
        _write_file(self.repo, "openspec/specs/greeting/spec.md", bad)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("#### Scenario:", res.stderr)

    def test_duplicate_requirement_id_across_specs_fails(self) -> None:
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        second = (
            VALID_SPEC.replace("greeting.py", "other.py")
            .replace("test_greeting.py", "test_other.py")
            .replace("# Capability: greeting", "# Capability: other")
        )
        _write_file(self.repo, "openspec/specs/other/spec.md", second)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Duplicate requirement ID `[REQ-001]`", res.stderr)

    def test_overlapping_generate_target_fails(self) -> None:
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        second = (
            VALID_SPEC.replace("# Capability: greeting", "# Capability: other")
            .replace("[REQ-001]", "[REQ-002]")
            .replace("test_greeting.py", "test_other.py")
        )
        _write_file(self.repo, "openspec/specs/other/spec.md", second)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("claimed by both", res.stderr)

    def test_invalid_delta_heading_fails(self) -> None:
        bad_delta = VALID_DELTA.replace("## ADDED Requirements", "## Extra Notes")
        _write_file(self.repo, "openspec/changes/add-farewell/specs/farewell/spec.md", bad_delta)
        res = self._validate()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("invalid delta heading", res.stderr)


class TestGitHooksAndDriftEnforcement(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        _init_git_repo(self.repo)
        self.base_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_agent_workflow_and_pre_push_pass(self) -> None:
        head_sha = _commit_greeting_feature(self.repo, agent="claude-code")

        # Verify prepare-commit-msg added Generated-By trailer
        msg = _run(self.repo, ["git", "log", "-1", "--format=%B"]).stdout
        self.assertIn("Generated-By: claude-code", msg)

        # Verify lockfile has no volatile timestamp keys
        lock = json.loads((self.repo / "openspec/spec-lock.json").read_text(encoding="utf-8"))
        self.assertIn("openspec/specs/greeting/spec.md", lock["specs"])
        self.assertEqual(lock["specs"]["openspec/specs/greeting/spec.md"]["generated_by"], "claude-code")

        # Verify pre-push passes with real range stdin
        push_stdin = f"refs/heads/main {head_sha} refs/heads/main {self.base_sha}\n"
        push_res = _run(self.repo, [str(self.repo / ".githooks/pre-push")], stdin=push_stdin)
        self.assertEqual(push_res.returncode, 0, push_res.stderr)

    def test_human_direct_code_edit_blocked_by_pre_commit(self) -> None:
        _commit_greeting_feature(self.repo)
        _write_file(self.repo, "src/greeting.py", VALID_CODE + "\n# manual edit\n")
        _run(self.repo, ["git", "add", "src/greeting.py"])
        res = _run(self.repo, ["git", "commit", "-m", "Manual tweak"])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Direct edits to managed code/test files are blocked", res.stderr)

    def test_partial_staging_blocked_by_pre_commit(self) -> None:
        _commit_greeting_feature(self.repo)
        _write_file(self.repo, "src/greeting.py", VALID_CODE + "\n# staged\n")
        _run(self.repo, ["git", "add", "src/greeting.py"])
        _write_file(self.repo, "src/greeting.py", VALID_CODE + "\n# staged\n# unstaged\n")
        res = _run(self.repo, ["git", "commit", "-m", "Partial"], env={"SPEC_AGENT": "claude-code"})
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Partial staging detected", res.stderr)

    def test_post_lock_hash_drift_blocked(self) -> None:
        _commit_greeting_feature(self.repo)
        _write_file(self.repo, "src/greeting.py", VALID_CODE + "\n# drifted\n")
        res = _run(self.repo, ["python3", "scripts/spec_guard.py", "verify", "--strict"])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("drifted from lockfile hash", res.stderr)

    def test_orphan_code_file_blocked_by_lock_and_verify(self) -> None:
        _commit_greeting_feature(self.repo)
        _write_file(self.repo, "src/orphan.py", "# GENERATED FROM SPEC: openspec/specs/greeting/spec.md\n")
        lock_res = _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"])
        self.assertNotEqual(lock_res.returncode, 0)
        self.assertIn("Orphan generated code file `src/orphan.py`", lock_res.stderr)

        ver_res = _run(self.repo, ["python3", "scripts/spec_guard.py", "verify", "--strict"])
        self.assertNotEqual(ver_res.returncode, 0)
        self.assertIn("Orphan generated code file `src/orphan.py`", ver_res.stderr)

    def test_missing_and_wrong_generated_header_blocked(self) -> None:
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        _write_file(self.repo, "tests/test_greeting.py", VALID_TEST)
        _write_file(self.repo, "src/greeting.py", "def greet(name): return name\n")
        res_missing = _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"])
        self.assertNotEqual(res_missing.returncode, 0)
        self.assertIn("missing required header", res_missing.stderr)

        wrong_code = "# GENERATED FROM SPEC: openspec/specs/other/spec.md\ndef greet(name): return name\n"
        _write_file(self.repo, "src/greeting.py", wrong_code)
        res_wrong = _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"])
        self.assertNotEqual(res_wrong.returncode, 0)
        self.assertIn("header points to `openspec/specs/other/spec.md`", res_wrong.stderr)

    def test_missing_requirement_traceability_blocked(self) -> None:
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        _write_file(self.repo, "src/greeting.py", VALID_CODE)
        untraced_test = """# GENERATED FROM SPEC: openspec/specs/greeting/spec.md
from src.greeting import greet


def test_greeting():
    assert greet("Ada") == "Hello, Ada!"
"""
        _write_file(self.repo, "tests/test_greeting.py", untraced_test)
        res = _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Requirement `[REQ-001]`", res.stderr)
        self.assertIn("not referenced in any linked `@test` file", res.stderr)

    def test_stale_spec_warns_locally_but_fails_strict_and_pre_push(self) -> None:
        prev_sha = _commit_greeting_feature(self.repo)
        updated_spec = VALID_SPEC.replace(
            '#### Scenario: Standard name',
            '#### Scenario: Empty name\n- **WHEN** `greet("   ")` is called\n- **THEN** it returns `"Hello, !"`\n\n#### Scenario: Standard name',
        )
        _write_file(self.repo, "openspec/specs/greeting/spec.md", updated_spec)
        _run(self.repo, ["git", "add", "openspec/specs/greeting/spec.md"])

        # Spec-only local commit succeeds with a clear warning
        commit_res = _run(self.repo, ["git", "commit", "-m", "Refine greeting spec"])
        self.assertEqual(commit_res.returncode, 0, commit_res.stderr)
        self.assertIn("WARNING:", commit_res.stderr)

        new_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

        # Strict verify fails
        strict_res = _run(self.repo, ["python3", "scripts/spec_guard.py", "verify", "--strict"])
        self.assertNotEqual(strict_res.returncode, 0)
        self.assertIn("has changed since `openspec/spec-lock.json` was last locked", strict_res.stderr)

        # Pre-push fails
        push_stdin = f"refs/heads/main {new_sha} refs/heads/main {prev_sha}\n"
        push_res = _run(self.repo, [str(self.repo / ".githooks/pre-push")], stdin=push_stdin)
        self.assertNotEqual(push_res.returncode, 0)

    def test_commit_msg_hook_blocks_missing_generated_by_trailer(self) -> None:
        _commit_greeting_feature(self.repo)
        _write_file(self.repo, "src/greeting.py", VALID_CODE + "\n# tweak\n")
        _run(self.repo, ["git", "add", "src/greeting.py"])
        msg_file = self.repo / ".git/TEST_MSG"
        msg_file.write_text("Manual tweak without trailer\n", encoding="utf-8")
        res = _run(self.repo, [str(self.repo / ".githooks/commit-msg"), str(msg_file)])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Generated-By:", res.stderr)

    def test_code_only_diff_without_spec_update_blocked_and_allowed_with_reason(self) -> None:
        feature_sha = _commit_greeting_feature(self.repo)
        updated_code = VALID_CODE.replace("name.strip()", "name.strip().title()")
        _write_file(self.repo, "src/greeting.py", updated_code)
        self.assertEqual(
            _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"]).returncode,
            0,
        )
        _run(self.repo, ["git", "add", "src/greeting.py", "openspec/spec-lock.json"])
        commit1 = _run(
            self.repo,
            ["git", "commit", "-m", "Change greeting casing"],
            env={"SPEC_AGENT": "claude-code"},
        )
        self.assertEqual(commit1.returncode, 0, commit1.stderr)
        bad_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

        # Range verify rejects code-only change without Spec-Regenerate-Reason
        bad_range = _run(
            self.repo,
            [
                "python3",
                "scripts/spec_guard.py",
                "verify",
                "--strict",
                "--base-ref",
                feature_sha,
                "--head-ref",
                bad_sha,
            ],
        )
        self.assertNotEqual(bad_range.returncode, 0)
        self.assertIn("Spec-Regenerate-Reason:", bad_range.stderr)

        # Amend commit with Spec-Regenerate-Reason trailer -> passes
        amend = _run(
            self.repo,
            [
                "git",
                "commit",
                "--amend",
                "-m",
                "Fix greeting bug\n\nGenerated-By: claude-code\nSpec-Regenerate-Reason: Bugfix per [REQ-001].",
            ],
            env={"SPEC_AGENT": "claude-code"},
        )
        self.assertEqual(amend.returncode, 0, amend.stderr)
        good_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

        good_range = _run(
            self.repo,
            [
                "python3",
                "scripts/spec_guard.py",
                "verify",
                "--strict",
                "--base-ref",
                feature_sha,
                "--head-ref",
                good_sha,
            ],
        )
        self.assertEqual(good_range.returncode, 0, good_range.stderr)

    def test_unarchived_change_blocked_with_code_edits_but_allowed_proposal_only(self) -> None:
        # Proposal-only branch with active change passes
        _write_file(self.repo, "openspec/changes/add-farewell/specs/farewell/spec.md", VALID_DELTA)
        _run(self.repo, ["git", "add", "."])
        prop_commit = _run(self.repo, ["git", "commit", "-m", "Add farewell proposal"])
        self.assertEqual(prop_commit.returncode, 0, prop_commit.stderr)
        prop_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

        prop_check = _run(
            self.repo,
            [
                "python3",
                "scripts/spec_guard.py",
                "verify",
                "--strict",
                "--base-ref",
                self.base_sha,
                "--head-ref",
                prop_sha,
            ],
        )
        self.assertEqual(prop_check.returncode, 0, prop_check.stderr)

        # Adding generated code while change remains unarchived fails range verify
        code_sha = _commit_greeting_feature(self.repo)
        blocked = _run(
            self.repo,
            [
                "python3",
                "scripts/spec_guard.py",
                "verify",
                "--strict",
                "--base-ref",
                prop_sha,
                "--head-ref",
                code_sha,
            ],
        )
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("Active unarchived OpenSpec change(s)", blocked.stderr)

    def test_range_verify_rejects_commit_without_generated_by_trailer(self) -> None:
        # Bypass local hook to simulate a developer committing with --no-verify
        _write_file(self.repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
        _write_file(self.repo, "src/greeting.py", VALID_CODE)
        _write_file(self.repo, "tests/test_greeting.py", VALID_TEST)
        assert _run(self.repo, ["python3", "scripts/spec_guard.py", "lock", "--agent", "claude-code"]).returncode == 0
        _run(self.repo, ["git", "add", "."])
        assert _run(self.repo, ["git", "commit", "--no-verify", "-m", "Bypassed hook"]).returncode == 0
        bypass_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

        res = _run(
            self.repo,
            [
                "python3",
                "scripts/spec_guard.py",
                "verify",
                "--strict",
                "--base-ref",
                self.base_sha,
                "--head-ref",
                bypass_sha,
            ],
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("without a valid `Generated-By: <agent>` trailer", res.stderr)

    def test_pre_push_skips_branch_deletion(self) -> None:
        push_stdin = f"(delete) {ZERO_SHA} refs/heads/old-branch {self.base_sha}\n"
        res = _run(self.repo, [str(self.repo / ".githooks/pre-push")], stdin=push_stdin)
        self.assertEqual(res.returncode, 0, res.stderr)


class TestSemanticAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        _init_git_repo(self.repo)
        self.base_sha = _run(self.repo, ["git", "rev-parse", "HEAD"]).stdout.strip()
        self.head_sha = _commit_greeting_feature(self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_extract_json_payload_plain_and_fenced(self) -> None:
        fenced = """Here is the audit result:
```json
{
  "status": "PASS",
  "summary": "All requirements satisfied.",
  "missing_requirements": [],
  "contradictions": [],
  "unrequested_behavior": []
}
```"""
        parsed = semantic_audit.extract_json_payload(fenced)
        self.assertEqual(parsed["status"], "PASS")
        self.assertEqual(parsed["missing_requirements"], [])

    def test_skips_gracefully_without_api_key(self) -> None:
        report = self.repo / "audit.md"
        with mock.patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "", "GEMINI_API_KEY": ""},
            clear=False,
        ):
            code = semantic_audit.main(
                [
                    "--root",
                    str(self.repo),
                    "--base-ref",
                    self.base_sha,
                    "--head-ref",
                    self.head_sha,
                    "--output-markdown",
                    str(report),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("SKIPPED", report.read_text(encoding="utf-8"))

    def test_dry_run_selects_changed_spec(self) -> None:
        code = semantic_audit.main(
            [
                "--root",
                str(self.repo),
                "--base-ref",
                self.base_sha,
                "--head-ref",
                self.head_sha,
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0)

    def test_mocked_anthropic_pass_and_fail_exit_codes(self) -> None:
        pass_report = self.repo / "pass.md"
        fail_report = self.repo / "fail.md"

        pass_json = json.dumps(
            {
                "status": "PASS",
                "summary": "Implementation matches [REQ-001].",
                "missing_requirements": [],
                "contradictions": [],
                "unrequested_behavior": [],
            }
        )
        fail_json = json.dumps(
            {
                "status": "FAIL",
                "summary": "Trimming missing.",
                "missing_requirements": ["[REQ-001] whitespace not trimmed"],
                "contradictions": [],
                "unrequested_behavior": [],
            }
        )

        with (
            mock.patch.dict(
                os.environ,
                {"ANTHROPIC_API_KEY": "sk-test", "OPENAI_API_KEY": "", "GEMINI_API_KEY": ""},
                clear=False,
            ),
            mock.patch.object(semantic_audit, "call_anthropic", return_value=pass_json),
        ):
            rc_pass = semantic_audit.main(
                [
                    "--root",
                    str(self.repo),
                    "--base-ref",
                    self.base_sha,
                    "--head-ref",
                    self.head_sha,
                    "--output-markdown",
                    str(pass_report),
                ]
            )
        self.assertEqual(rc_pass, 0)
        self.assertIn("**PASS**", pass_report.read_text(encoding="utf-8"))

        with (
            mock.patch.dict(
                os.environ,
                {"ANTHROPIC_API_KEY": "sk-test", "OPENAI_API_KEY": "", "GEMINI_API_KEY": ""},
                clear=False,
            ),
            mock.patch.object(semantic_audit, "call_anthropic", return_value=fail_json),
        ):
            rc_fail = semantic_audit.main(
                [
                    "--root",
                    str(self.repo),
                    "--base-ref",
                    self.base_sha,
                    "--head-ref",
                    self.head_sha,
                    "--output-markdown",
                    str(fail_report),
                ]
            )
        self.assertEqual(rc_fail, 1)
        fail_md = fail_report.read_text(encoding="utf-8")
        self.assertIn("**FAIL**", fail_md)
        self.assertIn("whitespace not trimmed", fail_md)

    def test_mocked_gemini_pass_fail_and_model_override(self) -> None:
        pass_report = self.repo / "gemini-pass.md"
        fail_report = self.repo / "gemini-fail.md"

        pass_json = json.dumps(
            {
                "status": "PASS",
                "summary": "Implementation matches [REQ-001].",
                "missing_requirements": [],
                "contradictions": [],
                "unrequested_behavior": [],
            }
        )
        fail_json = json.dumps(
            {
                "status": "FAIL",
                "summary": "Trimming missing.",
                "missing_requirements": ["[REQ-001] whitespace not trimmed"],
                "contradictions": [],
                "unrequested_behavior": [],
            }
        )

        env = {
            "ANTHROPIC_API_KEY": "",
            "OPENAI_API_KEY": "",
            "GEMINI_API_KEY": "gemini-test-key",
            "GEMINI_MODEL": "gemini-4-hydrogen",
        }

        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch.object(semantic_audit, "call_gemini", return_value=pass_json) as mock_call,
        ):
            rc_pass = semantic_audit.main(
                [
                    "--root",
                    str(self.repo),
                    "--base-ref",
                    self.base_sha,
                    "--head-ref",
                    self.head_sha,
                    "--output-markdown",
                    str(pass_report),
                ]
            )
        self.assertEqual(rc_pass, 0)
        mock_call.assert_called_once()
        self.assertEqual(mock_call.call_args.args[0], "gemini-test-key")
        self.assertEqual(mock_call.call_args.args[1], "gemini-4-hydrogen")
        pass_md = pass_report.read_text(encoding="utf-8")
        self.assertIn("**PASS**", pass_md)
        self.assertIn("`gemini` / `gemini-4-hydrogen`", pass_md)

        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch.object(semantic_audit, "call_gemini", return_value=fail_json),
        ):
            rc_fail = semantic_audit.main(
                [
                    "--root",
                    str(self.repo),
                    "--base-ref",
                    self.base_sha,
                    "--head-ref",
                    self.head_sha,
                    "--output-markdown",
                    str(fail_report),
                ]
            )
        self.assertEqual(rc_fail, 1)
        fail_md = fail_report.read_text(encoding="utf-8")
        self.assertIn("**FAIL**", fail_md)

    def test_call_gemini_request_and_response_parsing(self) -> None:
        captured: dict[str, object] = {}

        expected_text = json.dumps(
            {
                "status": "PASS",
                "summary": "All good.",
                "missing_requirements": [],
                "contradictions": [],
                "unrequested_behavior": [],
            }
        )
        response_payload = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "internal thought", "thought": True},
                            {"text": expected_text},
                        ]
                    }
                }
            ]
        }

        class FakeResponse:
            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps(response_payload).encode("utf-8")

        def fake_urlopen(req: object, timeout: int = 120) -> FakeResponse:
            captured["req"] = req
            captured["timeout"] = timeout
            return FakeResponse()

        with mock.patch.object(semantic_audit.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = semantic_audit.call_gemini("gm-secret", "models/gemini-3.8-flash", "diff context")

        req = captured["req"]
        self.assertEqual(
            req.full_url,  # type: ignore[attr-defined]
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        )
        self.assertEqual(req.get_header("X-goog-api-key"), "gm-secret")  # type: ignore[attr-defined]
        body = json.loads(req.data.decode("utf-8"))  # type: ignore[attr-defined]
        self.assertIn("systemInstruction", body)
        self.assertIn("contents", body)
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(result, expected_text)
        self.assertNotIn("internal thought", result)

    def test_working_tree_mode_detects_uncommitted_spec_and_code(self) -> None:
        greeting_py = self.repo / "src/greeting.py"
        greeting_py.write_text(
            greeting_py.read_text(encoding="utf-8") + "\n# uncommitted edit\n",
            encoding="utf-8",
        )
        rc = semantic_audit.main(
            [
                "--root",
                str(self.repo),
                "--base-ref",
                self.head_sha,
                "--working-tree",
                "--dry-run",
            ]
        )
        self.assertEqual(rc, 0)
        prompt, specs = semantic_audit._collect_context(
            self.repo,
            self.head_sha,
            "HEAD",
            working_tree=True,
        )
        self.assertIn("openspec/specs/greeting/spec.md", specs)
        self.assertIn("# uncommitted edit", prompt)


if __name__ == "__main__":
    unittest.main()
