#!/usr/bin/env python3
"""Unit and integration tests for the simplified ./spec workflow CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import spec_cli  # noqa: E402
import spec_guard  # noqa: E402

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

VALID_CODE_V2 = """# GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
def greet(name: str) -> str:
    cleaned = name.strip()
    return f"Hello, {cleaned}!"
"""

VALID_TEST = """# GENERATED FROM SPEC: openspec/specs/greeting/spec.md — DO NOT EDIT MANUALLY
from src.greeting import greet


def test_req_001_greeting():
    \"\"\"Verifies [REQ-001].\"\"\"
    assert greet(" Ada ") == "Hello, Ada!"
"""

VALID_DELTA = """<!-- @generate src/greeting.py -->
<!-- @test tests/test_greeting.py -->

## ADDED Requirements

### Requirement: [REQ-001] Format Personalized Greeting
The system SHALL return "Hello, <name>!" after trimming surrounding whitespace.

#### Scenario: Standard name
- **WHEN** `greet(" Ada ")` is called
- **THEN** it returns `"Hello, Ada!"`
"""

INVALID_DELTA = """## Random Heading

### Requirement: Missing ID
Does something nice.
"""

STUB_RUN_TESTS = """#!/usr/bin/env sh
set -eu
echo "stub tests ok"
"""


def _copy_cli_infra(dst: Path) -> None:
    """Copy minimal infra needed to test ./spec without recursion or iOS tooling."""
    for rel in (
        "spec",
        "openspec/config.yaml",
        "openspec/spec-policy.json",
        "openspec/schemas",
        ".githooks",
        "scripts/semantic_audit.py",
        "scripts/spec_cli.py",
        "scripts/spec_guard.py",
        "scripts/setup.sh",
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

    # Disable project test_command and install a fast stub run-tests.sh.
    policy_path = dst / "openspec/spec-policy.json"
    policy_data = json.loads(policy_path.read_text(encoding="utf-8"))
    policy_data["test_command"] = ""
    policy_path.write_text(json.dumps(policy_data, indent=2) + "\n", encoding="utf-8")

    stub_tests = dst / "scripts/run-tests.sh"
    stub_tests.write_text(STUB_RUN_TESTS, encoding="utf-8")

    for path in (
        dst / "spec",
        dst / "scripts/semantic_audit.py",
        dst / "scripts/spec_cli.py",
        dst / "scripts/spec_guard.py",
        dst / "scripts/setup.sh",
        stub_tests,
    ):
        path.chmod(0o755)
    for hook in (dst / ".githooks").iterdir():
        hook.chmod(0o755)


def _run(
    cwd: Path,
    cmd: list[str],
    env: dict[str, str] | None = None,
    hide_openspec: bool = False,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    merged_env.pop("SPEC_AGENT", None)
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        merged_env.pop(key, None)
    # Isolate temp repos from the user's global git config (e.g., global core.hooksPath).
    merged_env["GIT_CONFIG_NOSYSTEM"] = "1"
    merged_env["GIT_CONFIG_GLOBAL"] = os.devnull
    if hide_openspec:
        merged_env["PATH"] = _path_without_openspec(merged_env.get("PATH", ""))
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        text=True,
        capture_output=True,
        env=merged_env,
        check=False,
    )


def _path_without_openspec(path_env: str) -> str:
    kept: list[str] = []
    for part in path_env.split(os.pathsep):
        if not part:
            continue
        candidate = Path(part) / "openspec"
        if candidate.exists():
            continue
        kept.append(part)
    return os.pathsep.join(kept)


def _init_git_repo(repo: Path, configure_hooks: bool = True) -> None:
    _copy_cli_infra(repo)
    assert _run(repo, ["git", "init", "-b", "main"]).returncode == 0
    assert _run(repo, ["git", "config", "user.name", "Test User"]).returncode == 0
    assert _run(repo, ["git", "config", "user.email", "test@example.com"]).returncode == 0
    if configure_hooks:
        assert _run(repo, ["git", "config", "core.hooksPath", ".githooks"]).returncode == 0
    assert _run(repo, ["git", "add", "."]).returncode == 0
    res = _run(repo, ["git", "commit", "-m", "Initial template"])
    assert res.returncode == 0, res.stderr


def _write(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class TestRealRepoCli(unittest.TestCase):
    def test_help_and_status_on_real_repo(self) -> None:
        help_res = _run(REPO_ROOT, ["./spec", "--help"])
        self.assertEqual(help_res.returncode, 0, help_res.stderr)
        for cmd in (
            "init",
            "status",
            "new",
            "propose",
            "finish",
            "check",
            "push",
            "rebuild",
            "audit",
            "sync-template",
        ):
            self.assertIn(cmd, help_res.stdout)

        status_res = _run(REPO_ROOT, ["./spec", "status"])
        self.assertEqual(status_res.returncode, 0, status_res.stderr)
        self.assertIn("Spec-as-Source Status", status_res.stdout)
        self.assertIn("Next step:", status_res.stdout)

    def test_committed_antigravity_skills_match_cli_templates(self) -> None:
        expected_names = {
            "spec-bootstrap",
            "spec-draft",
            "spec-review",
            "spec-implement",
            "spec-refine",
            "spec-audit",
            "spec-sync-template",
        }
        self.assertEqual(set(spec_cli.AGENT_SKILLS.keys()), expected_names)
        stack_re = re.compile(r"\b(swift|ios|xcode|xcworkspace|xcodeproj)\b", re.IGNORECASE)
        for skill_name, expected_content in spec_cli.AGENT_SKILLS.items():
            skill_file = REPO_ROOT / ".agents" / "skills" / skill_name / "SKILL.md"
            self.assertTrue(skill_file.is_file(), f"Missing committed skill: {skill_file}")
            actual = skill_file.read_text(encoding="utf-8")
            self.assertTrue(actual.startswith("---\n"), f"{skill_file} must start with YAML frontmatter")
            self.assertIn(f"name: {skill_name}\n", actual)
            self.assertIn("description:", actual)
            self.assertIsNone(
                stack_re.search(actual),
                f"Skill `{skill_name}` must remain technology-agnostic",
            )
            self.assertEqual(actual, expected_content.strip() + "\n")


class TestSpecCliWorkflows(unittest.TestCase):
    def test_init_configures_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo, configure_hooks=False)

            status_before = _run(repo, ["./spec", "status"])
            self.assertEqual(status_before.returncode, 0, status_before.stderr)
            self.assertIn("Next step: ./spec init", status_before.stdout)

            init_res = _run(repo, ["./spec", "init"])
            self.assertEqual(init_res.returncode, 0, init_res.stderr)

            hooks_cfg = _run(repo, ["git", "config", "--get", "core.hooksPath"])
            self.assertEqual(hooks_cfg.stdout.strip(), ".githooks")

    def test_init_scaffolds_antigravity_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo, configure_hooks=False)

            # Dry-run prints actions and does not create .agents/skills/.
            dry_res = _run(repo, ["./spec", "--dry-run", "init"])
            self.assertEqual(dry_res.returncode, 0, dry_res.stderr)
            self.assertIn("[dry-run]", dry_res.stdout)
            self.assertFalse((repo / ".agents" / "skills").exists())

            # --no-agent-skills configures hooks without creating skills.
            no_skills_res = _run(repo, ["./spec", "init", "--no-agent-skills"])
            self.assertEqual(no_skills_res.returncode, 0, no_skills_res.stderr)
            hooks_cfg = _run(repo, ["git", "config", "--get", "core.hooksPath"])
            self.assertEqual(hooks_cfg.stdout.strip(), ".githooks")
            self.assertFalse((repo / ".agents" / "skills").exists())

            # Standard init creates all expected SKILL.md files with valid frontmatter.
            init_res = _run(repo, ["./spec", "init"])
            self.assertEqual(init_res.returncode, 0, init_res.stderr)
            for skill_name, expected_content in spec_cli.AGENT_SKILLS.items():
                skill_file = repo / ".agents" / "skills" / skill_name / "SKILL.md"
                self.assertTrue(skill_file.is_file(), f"Missing generated skill: {skill_file}")
                content = skill_file.read_text(encoding="utf-8")
                self.assertTrue(content.startswith("---\n"))
                self.assertIn(f"name: {skill_name}\n", content)
                self.assertIn("description:", content)
                self.assertEqual(content, expected_content.strip() + "\n")

            # Re-running init is non-destructive and preserves customized files.
            target = repo / ".agents" / "skills" / "spec-draft" / "SKILL.md"
            custom = "---\nname: spec-draft\ndescription: custom\n---\n\nCustom content.\n"
            target.write_text(custom, encoding="utf-8")

            rerun_res = _run(repo, ["./spec", "init"])
            self.assertEqual(rerun_res.returncode, 0, rerun_res.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), custom)
            self.assertIn("Kept existing:", rerun_res.stdout)

            # --force restores the default template content.
            force_res = _run(repo, ["./spec", "init", "--force"])
            self.assertEqual(force_res.returncode, 0, force_res.stderr)
            self.assertEqual(
                target.read_text(encoding="utf-8"),
                spec_cli.AGENT_SKILLS["spec-draft"].strip() + "\n",
            )

    def test_new_fallback_creates_branch_and_scaffolds_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)

            # Dry-run makes no branch or folder.
            dry_res = _run(repo, ["./spec", "--dry-run", "new", "greeting"], hide_openspec=True)
            self.assertEqual(dry_res.returncode, 0, dry_res.stderr)
            self.assertIn("[dry-run]", dry_res.stdout)
            self.assertFalse((repo / "openspec/changes/greeting").exists())

            # Real fallback creates feat/greeting branch and copies templates.
            res = _run(repo, ["./spec", "new", "greeting"], hide_openspec=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            branch = _run(repo, ["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
            self.assertEqual(branch, "feat/greeting")
            self.assertTrue((repo / "openspec/changes/greeting/proposal.md").is_file())
            self.assertTrue((repo / "openspec/changes/greeting/design.md").is_file())
            self.assertTrue((repo / "openspec/changes/greeting/tasks.md").is_file())
            self.assertTrue((repo / "openspec/changes/greeting/specs").is_dir())

            # Status recommends proposing the uncommitted change.
            status_res = _run(repo, ["./spec", "status"], hide_openspec=True)
            self.assertIn("./spec propose greeting", status_res.stdout)

            # --no-branch keeps current branch.
            res2 = _run(repo, ["./spec", "new", "farewell", "--no-branch"], hide_openspec=True)
            self.assertEqual(res2.returncode, 0, res2.stderr)
            branch_after = _run(repo, ["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
            self.assertEqual(branch_after, "feat/greeting")
            self.assertTrue((repo / "openspec/changes/farewell/proposal.md").is_file())

    def test_propose_validates_and_commits_and_rejects_invalid_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            self.assertEqual(_run(repo, ["./spec", "new", "greeting"], hide_openspec=True).returncode, 0)

            _write(repo, "openspec/changes/greeting/specs/greeting/spec.md", INVALID_DELTA)
            bad = _run(repo, ["./spec", "propose"], hide_openspec=True)
            self.assertNotEqual(bad.returncode, 0)

            _write(repo, "openspec/changes/greeting/specs/greeting/spec.md", VALID_DELTA)
            ok = _run(repo, ["./spec", "propose"], hide_openspec=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            msg = _run(repo, ["git", "log", "-1", "--format=%s"]).stdout.strip()
            self.assertEqual(msg, "Propose greeting specification")

            status_res = _run(repo, ["./spec", "status"], hide_openspec=True)
            self.assertIn("./spec finish greeting --agent <agent-name>", status_res.stdout)

            # Canonical spec commit flow.
            _write(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
            canon = _run(
                repo,
                ["./spec", "propose", "--canonical", "-m", "Add canonical greeting spec"],
                hide_openspec=True,
            )
            self.assertEqual(canon.returncode, 0, canon.stderr)
            msg2 = _run(repo, ["git", "log", "-1", "--format=%s"]).stdout.strip()
            self.assertEqual(msg2, "Add canonical greeting spec")

    def test_finish_end_to_end_archives_locks_verifies_and_commits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            base_sha = _run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

            self.assertEqual(_run(repo, ["./spec", "new", "greeting"], hide_openspec=True).returncode, 0)
            _write(repo, "openspec/changes/greeting/specs/greeting/spec.md", VALID_DELTA)
            self.assertEqual(_run(repo, ["./spec", "propose"], hide_openspec=True).returncode, 0)

            # Agent generates canonical spec, code, and test.
            _write(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
            _write(repo, "src/greeting.py", VALID_CODE)
            _write(repo, "tests/test_greeting.py", VALID_TEST)

            # Status recognizes active change + dirty managed files.
            status_dirty = _run(repo, ["./spec", "status"], hide_openspec=True)
            self.assertIn("Next step: ./spec finish greeting --agent <agent-name>", status_dirty.stdout)

            head_before = _run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip()

            # --dry-run does not archive or commit.
            dry = _run(repo, ["./spec", "finish", "--agent", "claude-code", "--dry-run"], hide_openspec=True)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertTrue((repo / "openspec/changes/greeting").is_dir())
            self.assertEqual(_run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip(), head_before)

            # --no-commit archives, locks, verifies, and leaves commit history unchanged.
            no_commit = _run(
                repo,
                ["./spec", "finish", "--agent", "claude-code", "--no-commit"],
                hide_openspec=True,
            )
            self.assertEqual(no_commit.returncode, 0, no_commit.stderr)
            self.assertFalse((repo / "openspec/changes/greeting").exists())
            self.assertTrue((repo / "openspec/changes/archive/greeting").is_dir())
            self.assertEqual(_run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip(), head_before)

            # Re-run finish with commit to test full commit + provenance trailers.
            fin = _run(
                repo,
                ["./spec", "finish", "--agent", "claude-code", "-m", "Implement greeting"],
                hide_openspec=True,
            )
            self.assertEqual(fin.returncode, 0, fin.stderr)
            commit_msg = _run(repo, ["git", "log", "-1", "--format=%B"]).stdout
            self.assertIn("Generated-By: claude-code", commit_msg)

            verify_res = _run(
                repo,
                [
                    "python3",
                    "scripts/spec_guard.py",
                    "verify",
                    "--strict",
                    "--base-ref",
                    base_sha,
                    "--head-ref",
                    "HEAD",
                ],
                hide_openspec=True,
            )
            self.assertEqual(verify_res.returncode, 0, verify_res.stderr)

            # Pure bugfix regeneration via --reason.
            mid_sha = _run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip()
            _write(repo, "src/greeting.py", VALID_CODE_V2)
            regen = _run(
                repo,
                [
                    "./spec",
                    "finish",
                    "--agent",
                    "codex",
                    "--reason",
                    "Refactor trimming per [REQ-001].",
                ],
                hide_openspec=True,
            )
            self.assertEqual(regen.returncode, 0, regen.stderr)
            regen_msg = _run(repo, ["git", "log", "-1", "--format=%B"]).stdout
            self.assertIn("Generated-By: codex", regen_msg)
            self.assertIn("Spec-Regenerate-Reason: Refactor trimming per [REQ-001].", regen_msg)

            verify_regen = _run(
                repo,
                [
                    "python3",
                    "scripts/spec_guard.py",
                    "verify",
                    "--strict",
                    "--base-ref",
                    mid_sha,
                    "--head-ref",
                    "HEAD",
                ],
                hide_openspec=True,
            )
            self.assertEqual(verify_regen.returncode, 0, verify_regen.stderr)

    def test_check_push_and_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            repo = base / "work"
            assert subprocess.run(["git", "init", "--bare", str(remote)], check=False, capture_output=True).returncode == 0
            _init_git_repo(repo)
            assert _run(repo, ["git", "remote", "add", "origin", str(remote)]).returncode == 0

            # Push initial main branch so origin/main exists.
            push_main = _run(repo, ["./spec", "push"], hide_openspec=True)
            self.assertEqual(push_main.returncode, 0, push_main.stderr)

            # Create feature and commit via ./spec.
            self.assertEqual(_run(repo, ["./spec", "new", "greeting"], hide_openspec=True).returncode, 0)
            _write(repo, "openspec/changes/greeting/specs/greeting/spec.md", VALID_DELTA)
            self.assertEqual(_run(repo, ["./spec", "propose"], hide_openspec=True).returncode, 0)
            _write(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
            _write(repo, "src/greeting.py", VALID_CODE)
            _write(repo, "tests/test_greeting.py", VALID_TEST)
            self.assertEqual(_run(repo, ["./spec", "finish", "--agent", "claude-code"], hide_openspec=True).returncode, 0)

            status_unpushed = _run(repo, ["./spec", "status"], hide_openspec=True)
            self.assertIn("Next step: ./spec push", status_unpushed.stdout)

            chk_quick = _run(repo, ["./spec", "check", "--quick"], hide_openspec=True)
            self.assertEqual(chk_quick.returncode, 0, chk_quick.stderr)
            self.assertNotIn("stub tests ok", chk_quick.stdout)

            chk_full = _run(repo, ["./spec", "check"], hide_openspec=True)
            self.assertEqual(chk_full.returncode, 0, chk_full.stderr)
            self.assertIn("stub tests ok", chk_full.stdout)

            push_feat = _run(repo, ["./spec", "push"], hide_openspec=True)
            self.assertEqual(push_feat.returncode, 0, push_feat.stderr)

            status_clean = _run(repo, ["./spec", "status"], hide_openspec=True)
            self.assertIn("Everything is in sync", status_clean.stdout)

            # Rebuild removes generated files but preserves .gitkeep.
            _write(repo, "src/nested/extra.py", VALID_CODE)
            reb = _run(repo, ["./spec", "rebuild", "--yes"], hide_openspec=True)
            self.assertEqual(reb.returncode, 0, reb.stderr)
            self.assertFalse((repo / "src/greeting.py").exists())
            self.assertFalse((repo / "src/nested").exists())
            self.assertFalse((repo / "tests/test_greeting.py").exists())
            self.assertTrue((repo / "src/.gitkeep").is_file())
            self.assertTrue((repo / "tests/.gitkeep").is_file())

    def test_semantic_audit_flags_on_check_finish_and_push(self) -> None:
        stub_audit = """#!/usr/bin/env python3
import os, sys
print("STUB_AUDIT_ARGS:", " ".join(sys.argv[1:]))
if os.environ.get("STUB_FAIL") == "1":
    sys.exit(1)
sys.exit(0)
"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            repo = base / "work"
            assert subprocess.run(["git", "init", "--bare", str(remote)], check=False, capture_output=True).returncode == 0
            _init_git_repo(repo)
            assert _run(repo, ["git", "remote", "add", "origin", str(remote)]).returncode == 0
            self.assertEqual(_run(repo, ["./spec", "push"], hide_openspec=True).returncode, 0)

            self.assertEqual(_run(repo, ["./spec", "new", "greeting"], hide_openspec=True).returncode, 0)
            _write(repo, "openspec/changes/greeting/specs/greeting/spec.md", VALID_DELTA)
            self.assertEqual(_run(repo, ["./spec", "propose"], hide_openspec=True).returncode, 0)
            _write(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
            _write(repo, "src/greeting.py", VALID_CODE)
            _write(repo, "tests/test_greeting.py", VALID_TEST)

            # --semantic fails when no API key is set.
            no_key = _run(repo, ["./spec", "check", "--quick", "--semantic"], hide_openspec=True)
            self.assertNotEqual(no_key.returncode, 0)

            # --dry-run --semantic prints semantic_audit.py with --require-key.
            dry = _run(repo, ["./spec", "check", "--dry-run", "--semantic"], hide_openspec=True)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("semantic_audit.py", dry.stdout)
            self.assertIn("--require-key", dry.stdout)

            # Install stub semantic auditor for deterministic CLI wiring checks.
            audit_path = repo / "scripts/semantic_audit.py"
            audit_path.write_text(stub_audit, encoding="utf-8")
            audit_path.chmod(0o755)
            # Commit stub so git working tree stays clean for subsequent finish/push checks.
            assert _run(repo, ["git", "add", "scripts/semantic_audit.py"]).returncode == 0
            assert _run(repo, ["git", "commit", "-m", "Install stub semantic auditor"]).returncode == 0

            # finish --semantic fails and blocks commit when audit fails.
            head_before = _run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip()
            fin_fail = _run(
                repo,
                ["./spec", "finish", "--agent", "claude-code", "--semantic"],
                env={"GEMINI_API_KEY": "dummy", "STUB_FAIL": "1"},
                hide_openspec=True,
            )
            self.assertNotEqual(fin_fail.returncode, 0)
            self.assertIn("--working-tree", fin_fail.stdout)
            self.assertIn("--require-key", fin_fail.stdout)
            self.assertEqual(_run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip(), head_before)

            # finish --semantic succeeds and commits when audit passes.
            fin_ok = _run(
                repo,
                ["./spec", "finish", "--agent", "claude-code", "--semantic"],
                env={"GEMINI_API_KEY": "dummy"},
                hide_openspec=True,
            )
            self.assertEqual(fin_ok.returncode, 0, fin_ok.stderr)
            self.assertIn("--working-tree", fin_ok.stdout)
            self.assertIn("--require-key", fin_ok.stdout)
            self.assertNotEqual(_run(repo, ["git", "rev-parse", "HEAD"]).stdout.strip(), head_before)

            # check auto-invokes semantic audit when an API key is set.
            chk_auto = _run(
                repo,
                ["./spec", "check", "--quick"],
                env={"GEMINI_API_KEY": "dummy"},
                hide_openspec=True,
            )
            self.assertEqual(chk_auto.returncode, 0, chk_auto.stderr)
            self.assertIn("STUB_AUDIT_ARGS:", chk_auto.stdout)

            # check --no-semantic skips semantic audit even when an API key is set.
            chk_skip = _run(
                repo,
                ["./spec", "check", "--quick", "--no-semantic"],
                env={"GEMINI_API_KEY": "dummy"},
                hide_openspec=True,
            )
            self.assertEqual(chk_skip.returncode, 0, chk_skip.stderr)
            self.assertNotIn("STUB_AUDIT_ARGS:", chk_skip.stdout)

            # push auto-invokes semantic audit and blocks push when audit fails.
            push_fail = _run(
                repo,
                ["./spec", "push"],
                env={"GEMINI_API_KEY": "dummy", "STUB_FAIL": "1"},
                hide_openspec=True,
            )
            self.assertNotEqual(push_fail.returncode, 0)
            self.assertIn("STUB_AUDIT_ARGS:", push_fail.stdout)

            push_ok = _run(
                repo,
                ["./spec", "push"],
                env={"GEMINI_API_KEY": "dummy"},
                hide_openspec=True,
            )
            self.assertEqual(push_ok.returncode, 0, push_ok.stderr)
            self.assertIn("STUB_AUDIT_ARGS:", push_ok.stdout)

    def test_audit_command_generates_local_bundle_without_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)

            # Add canonical spec and generated targets WITHOUT locking yet.
            _write(repo, "openspec/specs/greeting/spec.md", VALID_SPEC)
            _write(repo, "src/greeting.py", VALID_CODE)
            _write(repo, "tests/test_greeting.py", VALID_TEST)

            summary_res = _run(repo, ["./spec", "audit"], hide_openspec=True)
            self.assertEqual(summary_res.returncode, 0, summary_res.stderr)
            self.assertIn("openspec/specs/greeting/spec.md", summary_res.stdout)
            self.assertIn("src/greeting.py", summary_res.stdout)
            self.assertIn("tests/test_greeting.py", summary_res.stdout)
            self.assertIn("FRESH read-only review subagent", summary_res.stdout)

            prompt_res = _run(repo, ["./spec", "audit", "--prompt"], hide_openspec=True)
            self.assertEqual(prompt_res.returncode, 0, prompt_res.stderr)
            self.assertIn("missing_requirements", prompt_res.stdout)
            self.assertIn("contradictions", prompt_res.stdout)
            self.assertIn("unrequested_behavior", prompt_res.stdout)
            self.assertIn("openspec/specs/greeting/spec.md", prompt_res.stdout)
            self.assertIn("src/greeting.py", prompt_res.stdout)
            self.assertIn("tests/test_greeting.py", prompt_res.stdout)
            self.assertIn("direct verifying assertion", prompt_res.stdout)

            out_file = repo / "audit-prompt.md"
            out_res = _run(
                repo,
                ["./spec", "audit", "--output", str(out_file)],
                hide_openspec=True,
            )
            self.assertEqual(out_res.returncode, 0, out_res.stderr)
            self.assertTrue(out_file.is_file())
            self.assertIn("missing_requirements", out_file.read_text(encoding="utf-8"))

            # Reject passing both --working-tree and --committed.
            conflict_res = _run(
                repo,
                ["./spec", "audit", "--working-tree", "--committed"],
                hide_openspec=True,
            )
            self.assertNotEqual(conflict_res.returncode, 0)

            # Broken spec must fail validation gate before auditing.
            _write(
                repo,
                "openspec/specs/greeting/spec.md",
                VALID_SPEC.replace("SHALL", "might"),
            )
            bad_res = _run(repo, ["./spec", "audit"], hide_openspec=True)
            self.assertNotEqual(bad_res.returncode, 0)

    def test_sync_template_check_and_apply_preserves_project_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            upstream = base / "upstream-template"
            upstream.mkdir()
            downstream = base / "downstream-project"
            downstream.mkdir()

            # Build mock upstream template repo.
            upstream_manifest = {
                "schema_version": 1,
                "template_repo": "https://github.com/mstream/openspec-template.git",
                "template_branch": "main",
                "synced_commit": "",
                "template_managed_paths": [
                    "AGENTS.md",
                    "spec",
                    ".githooks",
                    ".agents/skills",
                    "scripts/spec_cli.py",
                ],
                "merge_carefully_paths": [
                    ".github/workflows/spec-guard.yml",
                ],
            }
            _write(upstream, "openspec/template-sync.json", json.dumps(upstream_manifest, indent=2) + "\n")
            _write(upstream, "AGENTS.md", "# AGENTS v2\n")
            _write(upstream, "spec", "#!/usr/bin/env sh\necho spec-v2\n")
            _write(upstream, ".githooks/pre-commit", "#!/usr/bin/env sh\nexit 0\n")
            _write(upstream, ".agents/skills/spec-audit/SKILL.md", "---\nname: spec-audit\n---\n# v2\n")
            _write(upstream, ".agents/skills/spec-extra/SKILL.md", "---\nname: spec-extra\n---\n# extra\n")
            _write(
                upstream,
                ".github/workflows/spec-guard.yml",
                "name: Guard\nruns-on: ubuntu-latest\n# upstream improvement\n",
            )
            _write(upstream, "scripts/spec_cli.py", "# spec_cli v2\n")
            assert _run(upstream, ["git", "init", "-b", "main"]).returncode == 0
            assert _run(upstream, ["git", "config", "user.name", "Template Author"]).returncode == 0
            assert _run(upstream, ["git", "config", "user.email", "tpl@example.com"]).returncode == 0
            assert _run(upstream, ["git", "add", "."]).returncode == 0
            assert _run(upstream, ["git", "commit", "-m", "Upstream template v2"]).returncode == 0
            upstream_sha = _run(upstream, ["git", "rev-parse", "HEAD"]).stdout.strip()

            # Build downstream cloned project repo with customizations and project-owned files.
            _init_git_repo(downstream)
            downstream_manifest = dict(upstream_manifest)
            downstream_manifest["synced_commit"] = "0000000"
            _write(downstream, "openspec/template-sync.json", json.dumps(downstream_manifest, indent=2) + "\n")
            _write(downstream, "AGENTS.md", "# AGENTS v1\n")
            _write(downstream, ".agents/skills/spec-obsolete/SKILL.md", "# obsolete\n")
            _write(
                downstream,
                ".github/workflows/spec-guard.yml",
                "name: Guard\nruns-on: custom-arm-runner\n",
            )
            _write(downstream, "openspec/config.yaml", "schema: spec-as-source\ncustom: project\n")
            _write(downstream, "openspec/specs/greeting/spec.md", VALID_SPEC)
            _write(downstream, "src/greeting.py", VALID_CODE)
            _write(downstream, "tests/test_greeting.py", VALID_TEST)
            policy_before = (downstream / "openspec/spec-policy.json").read_text(encoding="utf-8")

            # --check reports updates available (exit 0).
            chk = _run(
                downstream,
                ["./spec", "sync-template", "--check", "--repo", str(upstream), "--branch", "main"],
                hide_openspec=True,
            )
            self.assertEqual(chk.returncode, 0, chk.stderr)
            self.assertIn("UPDATES AVAILABLE", chk.stdout)

            # --check --strict exits 1 when updates are available.
            chk_strict = _run(
                downstream,
                ["./spec", "sync-template", "--check", "--strict", "--repo", str(upstream), "--branch", "main"],
                hide_openspec=True,
            )
            self.assertEqual(chk_strict.returncode, 1)

            # --dry-run does not modify AGENTS.md.
            dry = _run(
                downstream,
                ["./spec", "sync-template", "--dry-run", "--repo", str(upstream), "--branch", "main"],
                hide_openspec=True,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertEqual((downstream / "AGENTS.md").read_text(encoding="utf-8"), "# AGENTS v1\n")

            # Apply updates (preserving real scripts/spec_cli.py afterwards would not matter, it's in temp dir).
            apply_res = _run(
                downstream,
                ["./spec", "sync-template", "--repo", str(upstream), "--branch", "main"],
                hide_openspec=True,
            )
            self.assertEqual(apply_res.returncode, 0, apply_res.stderr)
            self.assertEqual((downstream / "AGENTS.md").read_text(encoding="utf-8"), "# AGENTS v2\n")
            self.assertTrue((downstream / ".agents/skills/spec-extra/SKILL.md").is_file())
            self.assertFalse((downstream / ".agents/skills/spec-obsolete/SKILL.md").exists())

            # Merge-carefully file kept intact with diff printed.
            self.assertEqual(
                (downstream / ".github/workflows/spec-guard.yml").read_text(encoding="utf-8"),
                "name: Guard\nruns-on: custom-arm-runner\n",
            )
            self.assertIn("custom-arm-runner", apply_res.stdout)
            self.assertIn("upstream improvement", apply_res.stdout)

            # Manifest records upstream SHA while preserving saved template_repo.
            saved_manifest = json.loads((downstream / "openspec/template-sync.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_manifest["synced_commit"], upstream_sha)
            self.assertEqual(saved_manifest["template_repo"], "https://github.com/mstream/openspec-template.git")

            # Project-owned files are untouched.
            self.assertEqual(
                (downstream / "openspec/config.yaml").read_text(encoding="utf-8"),
                "schema: spec-as-source\ncustom: project\n",
            )
            self.assertEqual((downstream / "openspec/spec-policy.json").read_text(encoding="utf-8"), policy_before)
            self.assertEqual((downstream / "openspec/specs/greeting/spec.md").read_text(encoding="utf-8"), VALID_SPEC)
            self.assertEqual((downstream / "src/greeting.py").read_text(encoding="utf-8"), VALID_CODE)
            self.assertEqual((downstream / "tests/test_greeting.py").read_text(encoding="utf-8"), VALID_TEST)

            # Re-checking via original CLI against updated downstream reports UP TO DATE even though
            # merge-carefully file keeps local stack customization.
            recheck = _run(
                downstream,
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts/spec_cli.py"),
                    "--root",
                    str(downstream),
                    "sync-template",
                    "--check",
                    "--strict",
                    "--repo",
                    str(upstream),
                    "--branch",
                    "main",
                ],
                hide_openspec=True,
            )
            self.assertEqual(recheck.returncode, 0, recheck.stdout + recheck.stderr)
            self.assertIn("UP TO DATE", recheck.stdout)


if __name__ == "__main__":
    unittest.main()
