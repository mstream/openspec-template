#!/usr/bin/env python3
"""Configure or audit the GitHub branch ruleset for Spec-as-Source enforcement.

Ensures the target ruleset (default: "Protect main") is active, requires the
configured status check (default: "OpenSpec & Spec-as-Source Guard"), and has
"Require branches to be up to date before merging"
(`strict_required_status_checks_policy: true`) enabled.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
from typing import Any

DEFAULT_RULESET_NAME = "Protect main"
DEFAULT_CHECK_CONTEXT = "OpenSpec & Spec-as-Source Guard"
DEFAULT_INTEGRATION_ID = 15368
WRITABLE_RULESET_KEYS = (
    "name",
    "target",
    "enforcement",
    "conditions",
    "rules",
    "bypass_actors",
)


def parse_github_repo(remote_url: str) -> str | None:
    """Parse a GitHub remote URL into `owner/repo`, or return None."""
    url = remote_url.strip()
    if not url:
        return None
    patterns = (
        r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?/?$",
        r"^ssh://git@github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$",
        r"^https?://(?:[^@/]+@)?github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$",
    )
    for pattern in patterns:
        match = re.match(pattern, url)
        if match:
            owner, repo = match.group(1), match.group(2)
            return f"{owner}/{repo}"
    return None


def _extract_writable_subset(ruleset: dict[str, Any]) -> dict[str, Any]:
    subset: dict[str, Any] = {}
    for key in WRITABLE_RULESET_KEYS:
        if key in ruleset:
            subset[key] = copy.deepcopy(ruleset[key])
    return subset


def is_ruleset_compliant(
    ruleset: dict[str, Any] | None,
    *,
    check_context: str,
) -> tuple[bool, list[str]]:
    """Return `(ok, reasons)` checking whether a ruleset meets strict policy."""
    if ruleset is None:
        return False, ["No matching GitHub ruleset found."]

    reasons: list[str] = []
    if ruleset.get("enforcement") != "active":
        reasons.append(f"Ruleset enforcement is {ruleset.get('enforcement')!r} (expected 'active').")

    rules = ruleset.get("rules")
    if not isinstance(rules, list):
        reasons.append("Ruleset has no valid 'rules' list.")
        return False, reasons

    status_rule = next(
        (r for r in rules if isinstance(r, dict) and r.get("type") == "required_status_checks"),
        None,
    )
    if status_rule is None:
        reasons.append("Missing 'required_status_checks' rule.")
        return False, reasons

    params = status_rule.get("parameters")
    if not isinstance(params, dict):
        reasons.append("Rule 'required_status_checks' has invalid parameters.")
        return False, reasons

    if params.get("strict_required_status_checks_policy") is not True:
        reasons.append(
            "strict_required_status_checks_policy is not enabled "
            "('Require branches to be up to date before merging' is off)."
        )

    checks = params.get("required_status_checks")
    contexts = [
        c.get("context")
        for c in (checks if isinstance(checks, list) else [])
        if isinstance(c, dict)
    ]
    if check_context not in contexts:
        reasons.append(f"Required status check {check_context!r} is missing.")

    return len(reasons) == 0, reasons


def build_ruleset_payload(
    existing: dict[str, Any] | None,
    *,
    ruleset_name: str,
    check_context: str,
    integration_id: int = DEFAULT_INTEGRATION_ID,
) -> tuple[dict[str, Any], bool]:
    """Build a writable GitHub ruleset payload and indicate whether anything changed."""
    if existing is None:
        payload: dict[str, Any] = {
            "name": ruleset_name,
            "target": "branch",
            "enforcement": "active",
            "conditions": {
                "ref_name": {
                    "exclude": [],
                    "include": ["~DEFAULT_BRANCH"],
                }
            },
            "bypass_actors": [],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {
                    "type": "pull_request",
                    "parameters": {
                        "required_approving_review_count": 1,
                        "dismiss_stale_reviews_on_push": False,
                        "required_reviewers": [],
                        "require_code_owner_review": True,
                        "require_last_push_approval": False,
                        "required_review_thread_resolution": False,
                    },
                },
                {
                    "type": "required_status_checks",
                    "parameters": {
                        "strict_required_status_checks_policy": True,
                        "do_not_enforce_on_create": False,
                        "required_status_checks": [
                            {
                                "context": check_context,
                                "integration_id": integration_id,
                            }
                        ],
                    },
                },
            ],
        }
        return payload, True

    before = _extract_writable_subset(existing)
    payload = copy.deepcopy(before)
    payload["name"] = existing.get("name", ruleset_name)
    payload["target"] = existing.get("target", "branch")
    payload["enforcement"] = "active"

    if "conditions" not in payload or not isinstance(payload["conditions"], dict):
        payload["conditions"] = {
            "ref_name": {
                "exclude": [],
                "include": ["~DEFAULT_BRANCH"],
            }
        }
    if "bypass_actors" not in payload or not isinstance(payload["bypass_actors"], list):
        payload["bypass_actors"] = []

    rules = payload.get("rules")
    if not isinstance(rules, list):
        rules = []
    payload["rules"] = rules

    status_rule = next(
        (r for r in rules if isinstance(r, dict) and r.get("type") == "required_status_checks"),
        None,
    )
    if status_rule is None:
        rules.append(
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": False,
                    "required_status_checks": [
                        {
                            "context": check_context,
                            "integration_id": integration_id,
                        }
                    ],
                },
            }
        )
    else:
        params = status_rule.get("parameters")
        if not isinstance(params, dict):
            params = {}
            status_rule["parameters"] = params
        params["strict_required_status_checks_policy"] = True
        params.setdefault("do_not_enforce_on_create", False)
        checks = params.get("required_status_checks")
        if not isinstance(checks, list):
            checks = []
            params["required_status_checks"] = checks
        if not any(isinstance(c, dict) and c.get("context") == check_context for c in checks):
            checks.append(
                {
                    "context": check_context,
                    "integration_id": integration_id,
                }
            )

    changed = payload != before
    return payload, changed


def _build_gh_env(github_user: str | None) -> dict[str, str]:
    env = os.environ.copy()
    if github_user:
        proc = subprocess.run(
            ["gh", "auth", "token", "--user", github_user],
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            stderr = proc.stderr.strip() or "no token returned"
            raise RuntimeError(f"Failed to retrieve gh auth token for user {github_user!r}: {stderr}")
        env["GH_TOKEN"] = proc.stdout.strip()
    return env


def _detect_repo() -> str:
    proc = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Unable to detect origin remote URL. Pass --repo OWNER/REPO explicitly."
        )
    repo = parse_github_repo(proc.stdout)
    if not repo:
        raise RuntimeError(
            f"Remote URL {proc.stdout.strip()!r} is not a recognized GitHub URL. "
            "Pass --repo OWNER/REPO explicitly."
        )
    return repo


def _gh_api(
    endpoint: str,
    *,
    env: dict[str, str],
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> Any:
    cmd = ["gh", "api"]
    if method != "GET":
        cmd.extend(["--method", method])
    cmd.append(endpoint)
    stdin_data: str | None = None
    if payload is not None:
        cmd.extend(["--input", "-"])
        stdin_data = json.dumps(payload)

    proc = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        env=env,
        input=stdin_data,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"gh api {method} {endpoint} failed: {err}")
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def _find_matching_ruleset(
    repo: str,
    *,
    ruleset_name: str,
    env: dict[str, str],
) -> dict[str, Any] | None:
    summaries = _gh_api(f"repos/{repo}/rulesets", env=env)
    if not isinstance(summaries, list):
        return None

    exact = next(
        (s for s in summaries if isinstance(s, dict) and s.get("name") == ruleset_name),
        None,
    )
    if exact is not None and "id" in exact:
        return _gh_api(f"repos/{repo}/rulesets/{exact['id']}", env=env)

    # Fallback: if there is exactly one active branch ruleset targeting ~DEFAULT_BRANCH.
    default_branch_matches: list[dict[str, Any]] = []
    for summary in summaries:
        if (
            isinstance(summary, dict)
            and summary.get("target") == "branch"
            and summary.get("enforcement") == "active"
            and "id" in summary
        ):
            full = _gh_api(f"repos/{repo}/rulesets/{summary['id']}", env=env)
            includes = (
                full.get("conditions", {}).get("ref_name", {}).get("include", [])
                if isinstance(full, dict)
                else []
            )
            if isinstance(includes, list) and "~DEFAULT_BRANCH" in includes:
                default_branch_matches.append(full)
    if len(default_branch_matches) == 1:
        return default_branch_matches[0]
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Configure or audit a GitHub branch ruleset with strict "
            "up-to-date required status checks."
        )
    )
    parser.add_argument("--repo", help="GitHub repository in OWNER/REPO format (default: from git origin).")
    parser.add_argument("--ruleset-name", default=DEFAULT_RULESET_NAME, help=f"Ruleset name (default: {DEFAULT_RULESET_NAME!r}).")
    parser.add_argument("--check-context", default=DEFAULT_CHECK_CONTEXT, help=f"Required status check context (default: {DEFAULT_CHECK_CONTEXT!r}).")
    parser.add_argument("--integration-id", type=int, default=DEFAULT_INTEGRATION_ID, help=f"GitHub App integration ID (default: {DEFAULT_INTEGRATION_ID}).")
    parser.add_argument("--github-user", help="Optional gh auth account name to retrieve token for without switching defaults.")
    parser.add_argument("--check", action="store_true", help="Read-only compliance check; exits 0 if compliant, 1 otherwise.")
    parser.add_argument("--dry-run", action="store_true", help="Print the API method, endpoint, and JSON payload without mutating GitHub.")
    args = parser.parse_args(argv)

    try:
        repo = args.repo or _detect_repo()
        env = _build_gh_env(args.github_user)
        existing = _find_matching_ruleset(repo, ruleset_name=args.ruleset_name, env=env)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    compliant, reasons = is_ruleset_compliant(existing, check_context=args.check_context)

    if args.check:
        if compliant:
            assert existing is not None
            print(
                f"OK: Ruleset {existing.get('name')!r} (id={existing.get('id')}) on {repo} is compliant "
                f"(strict_required_status_checks_policy=true, check={args.check_context!r})."
            )
            return 0
        print(f"NOT COMPLIANT ({repo}):", file=sys.stderr)
        for reason in reasons:
            print(f"  - {reason}", file=sys.stderr)
        return 1

    payload, changed = build_ruleset_payload(
        existing,
        ruleset_name=args.ruleset_name,
        check_context=args.check_context,
        integration_id=args.integration_id,
    )

    if existing is not None and not changed:
        print(
            f"No changes needed: ruleset {existing.get('name')!r} (id={existing.get('id')}) on {repo} "
            f"already enforces strict_required_status_checks_policy=true with {args.check_context!r}."
        )
        return 0

    if existing is None:
        method = "POST"
        endpoint = f"repos/{repo}/rulesets"
    else:
        method = "PUT"
        endpoint = f"repos/{repo}/rulesets/{existing['id']}"

    if args.dry_run:
        print(f"[dry-run] {method} {endpoint}")
        print(json.dumps(payload, indent=2))
        return 0

    try:
        result = _gh_api(endpoint, env=env, method=method, payload=payload)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    ruleset_id = result.get("id") if isinstance(result, dict) else (existing.get("id") if existing else None)
    name = result.get("name") if isinstance(result, dict) else payload["name"]
    action = "Created" if existing is None else "Updated"
    print(
        f"{action} ruleset {name!r} (id={ruleset_id}) on {repo}: "
        f"strict_required_status_checks_policy=true, required check={args.check_context!r}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
