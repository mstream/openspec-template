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


def cmd_init(root: Path, args: argparse.Namespace) -> int:
    script = root / "scripts" / "setup.sh"
    if not script.is_file():
        print("ERROR: scripts/setup.sh not found.", file=sys.stderr)
        return 1
    res = _run_cmd(root, [str(script)], dry_run=args.dry_run)
    return res.returncode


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

    return 0


def cmd_push(root: Path, args: argparse.Namespace) -> int:
    branch = _get_branch_name(root)
    if branch in ("HEAD", "(unknown)"):
        print("ERROR: cannot push from a detached HEAD. Checkout a branch first.", file=sys.stderr)
        return 1

    check_args = argparse.Namespace(quick=args.skip_tests, dry_run=args.dry_run)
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

    p_init = sub.add_parser("init", parents=[common], help="Configure git hooks and inspect repo health.")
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
    p_finish.set_defaults(func=cmd_finish)

    p_check = sub.add_parser("check", parents=[common], help="Run strict validation, drift checks, and tests.")
    p_check.add_argument("--quick", action="store_true", help="Skip running ./scripts/run-tests.sh.")
    p_check.set_defaults(func=cmd_check)

    p_push = sub.add_parser("push", parents=[common], help="Run checks and push the current branch with upstream tracking.")
    p_push.add_argument("--remote", default="origin", help="Git remote name (default: origin).")
    p_push.add_argument("--skip-tests", action="store_true", help="Skip test suite during pre-push check.")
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
