"""Unit tests for scripts/configure-github-ruleset.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "configure-github-ruleset.py"
SPEC = importlib.util.spec_from_file_location("configure_github_ruleset", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
ruleset_mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ruleset_mod)


class TestParseGitHubRepo(unittest.TestCase):
    def test_parses_supported_github_remotes(self) -> None:
        cases = {
            "git@github.com:acme/sample-repo.git": "acme/sample-repo",
            "git@github.com:acme/sample-repo": "acme/sample-repo",
            "ssh://git@github.com/acme/sample-repo.git": "acme/sample-repo",
            "https://github.com/acme/sample-repo.git": "acme/sample-repo",
            "https://github.com/acme/sample-repo": "acme/sample-repo",
            "https://x-access-token:abc@github.com/acme/sample-repo.git": "acme/sample-repo",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ruleset_mod.parse_github_repo(raw), expected)

    def test_rejects_non_github_urls(self) -> None:
        for raw in ("", "https://gitlab.com/org/repo.git", "/tmp/local-repo"):
            with self.subTest(raw=raw):
                self.assertIsNone(ruleset_mod.parse_github_repo(raw))


class TestRulesetComplianceAndPayload(unittest.TestCase):
    def _sample_existing(self, *, strict: bool = False, include_check: bool = True, enforcement: str = "active") -> dict:
        checks = (
            [{"context": "OpenSpec & Spec-as-Source Guard", "integration_id": 15368}]
            if include_check
            else [{"context": "Other Check", "integration_id": 999}]
        )
        return {
            "id": 30052104,
            "node_id": "RRS_read_only",
            "source": "acme/sample-repo",
            "source_type": "Repository",
            "created_at": "2026-12-20T16:08:47Z",
            "updated_at": "2026-12-20T16:17:45Z",
            "current_user_can_bypass": "always",
            "_links": {"self": {"href": "https://api.github.com/repos/acme/sample-repo/rulesets/30052104"}},
            "name": "Protect main",
            "target": "branch",
            "enforcement": enforcement,
            "conditions": {"ref_name": {"exclude": [], "include": ["~DEFAULT_BRANCH"]}},
            "bypass_actors": [{"actor_id": 667527, "actor_type": "User", "bypass_mode": "always"}],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {
                    "type": "pull_request",
                    "parameters": {
                        "required_approving_review_count": 1,
                        "require_code_owner_review": True,
                    },
                },
                {
                    "type": "required_status_checks",
                    "parameters": {
                        "strict_required_status_checks_policy": strict,
                        "do_not_enforce_on_create": False,
                        "required_status_checks": checks,
                    },
                },
            ],
        }

    def test_update_existing_enables_strict_and_strips_read_only_keys(self) -> None:
        existing = self._sample_existing(strict=False, include_check=True)
        payload, changed = ruleset_mod.build_ruleset_payload(
            existing,
            ruleset_name="Protect main",
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertTrue(changed)
        for ro_key in ("id", "node_id", "source", "source_type", "created_at", "updated_at", "current_user_can_bypass", "_links"):
            self.assertNotIn(ro_key, payload)
        self.assertEqual(payload["bypass_actors"], existing["bypass_actors"])
        status_rule = next(r for r in payload["rules"] if r["type"] == "required_status_checks")
        self.assertTrue(status_rule["parameters"]["strict_required_status_checks_policy"])
        self.assertEqual(len(status_rule["parameters"]["required_status_checks"]), 1)

    def test_update_existing_is_idempotent_when_already_compliant(self) -> None:
        existing = self._sample_existing(strict=True, include_check=True)
        payload, changed = ruleset_mod.build_ruleset_payload(
            existing,
            ruleset_name="Protect main",
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertFalse(changed)
        self.assertEqual(payload["enforcement"], "active")

    def test_create_new_ruleset_when_missing(self) -> None:
        payload, changed = ruleset_mod.build_ruleset_payload(
            None,
            ruleset_name="Protect main",
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertTrue(changed)
        compliant, reasons = ruleset_mod.is_ruleset_compliant(
            payload,
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertTrue(compliant, reasons)
        self.assertEqual(payload["conditions"]["ref_name"]["include"], ["~DEFAULT_BRANCH"])

    def test_is_ruleset_compliant_reports_violations(self) -> None:
        ok, reasons = ruleset_mod.is_ruleset_compliant(
            self._sample_existing(strict=True, include_check=True),
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

        ok, reasons = ruleset_mod.is_ruleset_compliant(
            self._sample_existing(strict=False, include_check=True),
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertFalse(ok)
        self.assertTrue(any("strict_required_status_checks_policy" in r for r in reasons))

        ok, reasons = ruleset_mod.is_ruleset_compliant(
            self._sample_existing(strict=True, include_check=False),
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertFalse(ok)
        self.assertTrue(any("OpenSpec & Spec-as-Source Guard" in r for r in reasons))

        ok, reasons = ruleset_mod.is_ruleset_compliant(
            self._sample_existing(strict=True, include_check=True, enforcement="evaluate"),
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertFalse(ok)
        self.assertTrue(any("enforcement" in r for r in reasons))

        ok, reasons = ruleset_mod.is_ruleset_compliant(
            None,
            check_context="OpenSpec & Spec-as-Source Guard",
        )
        self.assertFalse(ok)
        self.assertEqual(len(reasons), 1)


if __name__ == "__main__":
    unittest.main()
