#!/usr/bin/env python3
"""Spec-as-Source enforcement engine for OpenSpec repositories.

Zero-dependency Python 3.10+ stdlib tool that enforces:
1. Canonical and delta OpenSpec structural validity (compatible with `openspec validate --strict`).
2. Strict 1:1 mapping between canonical specs and generated code/test files (`@generate`/`@test`).
3. `GENERATED FROM SPEC:` ownership headers on all non-binary managed files.
4. Bidirectional SHA-256 lockfile synchronization (`openspec/spec-lock.json`).
5. Requirement-to-test traceability (`[REQ-XXX]` referenced in linked `@test` files).
6. Agent-only provenance (`SPEC_AGENT` env var on commit, `Generated-By:` git trailers).
7. Spec-first change discipline (code changes require spec changes or `Spec-Regenerate-Reason:`).
8. No unarchived active OpenSpec changes when shipping generated code edits.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ZERO_SHA = "0" * 40
DEFAULT_POLICY_PATH = "openspec/spec-policy.json"
DEFAULT_CONFIG_PATH = "openspec/config.yaml"
DEFAULT_SCHEMA_PATH = "openspec/schemas/spec-as-source/schema.yaml"

REQ_ID_RE = re.compile(r"\[([A-Z][A-Z0-9_-]*-\d+)\]")
RFC2119_RE = re.compile(r"\b(SHALL|MUST)\b")
WHEN_RE = re.compile(r"^\s*[-*]\s+\*\*WHEN\*\*(?:\s|$)")
THEN_RE = re.compile(r"^\s*[-*]\s+\*\*THEN\*\*(?:\s|$)")
PLACEHOLDER_RE = re.compile(r"\b(TBD|TODO|FIXME|XXX)\b", re.IGNORECASE)

TARGET_BULLET_RE = re.compile(
    r"^\s*[-*]\s+`?@(generate|test)`?\s+`?([^`\s]+)`?(?:\s+.*)?$"
)
TARGET_COMMENT_RE = re.compile(
    r"<!--\s*@(generate|test)\s+([^\s>]+)\s*-->"
)

VALID_DELTA_HEADINGS = {
    "ADDED Requirements",
    "MODIFIED Requirements",
    "REMOVED Requirements",
    "RENAMED Requirements",
}
VALID_CANONICAL_H2 = {
    "Purpose",
    "Requirements",
}


@dataclasses.dataclass(frozen=True)
class Policy:
    schema_version: int
    spec_dir: str
    changes_dir: str
    archive_dir: str
    lockfile: str
    managed_code_dirs: tuple[str, ...]
    managed_test_dirs: tuple[str, ...]
    exempt_paths: frozenset[str]
    generated_header_marker: str
    generated_header_max_lines: int
    require_generated_header: bool
    require_spec_lock: bool
    require_requirement_traceability: bool
    require_agent_provenance: bool
    require_spec_change_with_code_change: bool
    forbid_unarchived_changes_with_code_edits: bool
    agent_name_pattern: str
    binary_extensions_skip_header: frozenset[str]
    test_command: str


@dataclasses.dataclass
class ParsedScenario:
    name: str
    line_no: int
    has_when: bool
    has_then: bool


@dataclasses.dataclass
class ParsedRequirement:
    header: str
    req_id: str | None
    line_no: int
    body_lines: list[str]
    scenarios: list[ParsedScenario]


@dataclasses.dataclass
class ParsedSpec:
    rel_path: str
    sha256: str
    purpose_text: str
    code_targets: list[str]
    test_targets: list[str]
    requirements: list[ParsedRequirement]
    h2_headings: list[str]
    errors: list[str]


@dataclasses.dataclass
class ValidationResult:
    specs: list[ParsedSpec]
    delta_files: list[str]
    errors: list[str]


def normalize_rel_path(raw: str) -> str:
    """Normalize a repo-relative path to POSIX format without leading './'."""
    cleaned = raw.strip().replace("\\", "/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    normalized = posixpath.normpath(cleaned)
    return "" if normalized == "." else normalized


def is_safe_rel_path(rel_path: str) -> bool:
    if not rel_path or rel_path.startswith("/") or rel_path.startswith(".."):
        return False
    if "/../" in f"/{rel_path}/":
        return False
    if re.match(r"^[A-Za-z]:", rel_path):
        return False
    return True


def is_under_dir(rel_path: str, directory: str) -> bool:
    d = normalize_rel_path(directory).rstrip("/")
    p = normalize_rel_path(rel_path)
    return p == d or p.startswith(f"{d}/")


def is_managed_code(rel_path: str, policy: Policy) -> bool:
    p = normalize_rel_path(rel_path)
    if p in policy.exempt_paths:
        return False
    return any(is_under_dir(p, d) for d in policy.managed_code_dirs)


def is_managed_test(rel_path: str, policy: Policy) -> bool:
    p = normalize_rel_path(rel_path)
    if p in policy.exempt_paths:
        return False
    return any(is_under_dir(p, d) for d in policy.managed_test_dirs)


def is_managed_path(rel_path: str, policy: Policy) -> bool:
    return is_managed_code(rel_path, policy) or is_managed_test(rel_path, policy)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_binary_file(path: Path, policy: Policy) -> bool:
    if path.suffix.lower() in policy.binary_extensions_skip_header:
        return True
    try:
        with path.open("rb") as fh:
            sample = fh.read(1024)
        return b"\x00" in sample
    except OSError:
        return False


def load_policy(root: Path) -> Policy:
    policy_path = root / DEFAULT_POLICY_PATH
    if not policy_path.is_file():
        raise RuntimeError(f"Missing policy file: {DEFAULT_POLICY_PATH}")
    try:
        data = json.loads(policy_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {DEFAULT_POLICY_PATH}: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"{DEFAULT_POLICY_PATH} must contain a JSON object")

    return Policy(
        schema_version=int(data.get("schema_version", 1)),
        spec_dir=normalize_rel_path(data.get("spec_dir", "openspec/specs")),
        changes_dir=normalize_rel_path(data.get("changes_dir", "openspec/changes")),
        archive_dir=normalize_rel_path(data.get("archive_dir", "openspec/changes/archive")),
        lockfile=normalize_rel_path(data.get("lockfile", "openspec/spec-lock.json")),
        managed_code_dirs=tuple(normalize_rel_path(d) for d in data.get("managed_code_dirs", ["src"])),
        managed_test_dirs=tuple(normalize_rel_path(d) for d in data.get("managed_test_dirs", ["tests"])),
        exempt_paths=frozenset(normalize_rel_path(p) for p in data.get("exempt_paths", [])),
        generated_header_marker=str(data.get("generated_header_marker", "GENERATED FROM SPEC:")),
        generated_header_max_lines=int(data.get("generated_header_max_lines", 20)),
        require_generated_header=bool(data.get("require_generated_header", True)),
        require_spec_lock=bool(data.get("require_spec_lock", True)),
        require_requirement_traceability=bool(data.get("require_requirement_traceability", True)),
        require_agent_provenance=bool(data.get("require_agent_provenance", True)),
        require_spec_change_with_code_change=bool(data.get("require_spec_change_with_code_change", True)),
        forbid_unarchived_changes_with_code_edits=bool(
            data.get("forbid_unarchived_changes_with_code_edits", True)
        ),
        agent_name_pattern=str(data.get("agent_name_pattern", r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$")),
        binary_extensions_skip_header=frozenset(
            ext.lower() for ext in data.get("binary_extensions_skip_header", [])
        ),
        test_command=str(data.get("test_command", "")),
    )


def validate_base_config(root: Path, policy: Policy) -> list[str]:
    """Validate presence and minimal structure of OpenSpec config & custom schema."""
    errors: list[str] = []
    config_path = root / DEFAULT_CONFIG_PATH
    if not config_path.is_file():
        errors.append(f"Missing OpenSpec config file: {DEFAULT_CONFIG_PATH}")
    else:
        cfg_text = config_path.read_text(encoding="utf-8")
        if not re.search(r"^\s*schema\s*:\s*\S+", cfg_text, re.MULTILINE):
            errors.append(f"{DEFAULT_CONFIG_PATH} must define a `schema:` field.")

    schema_path = root / DEFAULT_SCHEMA_PATH
    if not schema_path.is_file():
        errors.append(f"Missing custom OpenSpec schema: {DEFAULT_SCHEMA_PATH}")
    else:
        schema_text = schema_path.read_text(encoding="utf-8")
        for required_key in ("name:", "version:", "artifacts:"):
            if not re.search(rf"^\s*{re.escape(required_key)}", schema_text, re.MULTILINE):
                errors.append(f"{DEFAULT_SCHEMA_PATH} missing required key `{required_key}`.")
        templates_dir = schema_path.parent / "templates"
        for m in re.finditer(r"^\s*template\s*:\s*['\"]?([^'\"\s]+)['\"]?", schema_text, re.MULTILINE):
            tmpl_name = m.group(1)
            if not (templates_dir / tmpl_name).is_file():
                errors.append(
                    f"{DEFAULT_SCHEMA_PATH} references missing template: templates/{tmpl_name}"
                )

    if not policy.managed_code_dirs:
        errors.append(f"{DEFAULT_POLICY_PATH} must define at least one directory in `managed_code_dirs`.")
    try:
        re.compile(policy.agent_name_pattern)
    except re.error as exc:
        errors.append(f"{DEFAULT_POLICY_PATH} has invalid `agent_name_pattern`: {exc}")

    return errors


def _strip_fenced_code_blocks(lines: list[str]) -> list[tuple[int, str]]:
    """Return (1-based line_no, line) excluding lines inside fenced code blocks."""
    result: list[tuple[int, str]] = []
    in_fence = False
    fence_marker = ""
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if not in_fence:
            result.append((idx, line))
    return result


def _parse_targets(lines: list[tuple[int, str]]) -> tuple[list[str], list[str]]:
    code_targets: list[str] = []
    test_targets: list[str] = []
    for _, line in lines:
        m = TARGET_BULLET_RE.match(line)
        if not m:
            m = TARGET_COMMENT_RE.search(line)
        if m:
            kind, raw_path = m.group(1), m.group(2)
            norm = normalize_rel_path(raw_path)
            if kind == "generate":
                code_targets.append(norm)
            else:
                test_targets.append(norm)
    return code_targets, test_targets


def _parse_requirements_from_section(
    section_lines: list[tuple[int, str]],
) -> list[ParsedRequirement]:
    requirements: list[ParsedRequirement] = []
    current_req: ParsedRequirement | None = None
    current_scenario: ParsedScenario | None = None

    for line_no, line in section_lines:
        req_match = re.match(r"^###\s+Requirement:\s*(.*)$", line)
        if req_match:
            header = req_match.group(1).strip()
            id_match = REQ_ID_RE.search(header)
            current_req = ParsedRequirement(
                header=header,
                req_id=id_match.group(1) if id_match else None,
                line_no=line_no,
                body_lines=[],
                scenarios=[],
            )
            requirements.append(current_req)
            current_scenario = None
            continue

        if re.match(r"^###\s+", line):
            # Another H3 inside Requirements ends the previous requirement block.
            current_req = None
            current_scenario = None
            continue

        scen_match = re.match(r"^####\s+Scenario:\s*(.*)$", line)
        if scen_match and current_req is not None:
            current_scenario = ParsedScenario(
                name=scen_match.group(1).strip(),
                line_no=line_no,
                has_when=False,
                has_then=False,
            )
            current_req.scenarios.append(current_scenario)
            continue

        if current_req is not None:
            if current_scenario is not None:
                if WHEN_RE.search(line):
                    current_scenario.has_when = True
                if THEN_RE.search(line):
                    current_scenario.has_then = True
            else:
                current_req.body_lines.append(line)

    return requirements


def parse_canonical_spec(root: Path, spec_path: Path, policy: Policy) -> ParsedSpec:
    rel_path = normalize_rel_path(spec_path.relative_to(root).as_posix())
    raw_lines = spec_path.read_text(encoding="utf-8").splitlines()
    lines = _strip_fenced_code_blocks(raw_lines)
    errors: list[str] = []

    h2_sections: list[tuple[str, int, list[tuple[int, str]]]] = []
    current_h2: str | None = None
    current_h2_line = 0
    current_lines: list[tuple[int, str]] = []

    for line_no, line in lines:
        m = re.match(r"^##\s+(.*)$", line)
        if m:
            if current_h2 is not None:
                h2_sections.append((current_h2, current_h2_line, current_lines))
            current_h2 = m.group(1).strip()
            current_h2_line = line_no
            current_lines = []
        elif current_h2 is not None:
            current_lines.append((line_no, line))
    if current_h2 is not None:
        h2_sections.append((current_h2, current_h2_line, current_lines))

    h2_headings = [name for name, _, _ in h2_sections]
    section_map: dict[str, list[tuple[int, str]]] = {
        name: sec_lines for name, _, sec_lines in h2_sections
    }

    for h2 in h2_headings:
        if h2 not in VALID_CANONICAL_H2:
            errors.append(
                f"{rel_path}: unexpected level-2 heading `## {h2}` "
                "(only `## Purpose` and `## Requirements` are allowed for strict OpenSpec compatibility)."
            )

    if "Purpose" not in section_map:
        errors.append(f"{rel_path}: missing required `## Purpose` section.")
    if "Requirements" not in section_map:
        errors.append(f"{rel_path}: missing required `## Requirements` section.")

    purpose_narrative_lines: list[str] = []
    if "Purpose" in section_map:
        in_targets_sub = False
        for _, line in section_map["Purpose"]:
            if re.match(r"^###\s+Targets\b", line):
                in_targets_sub = True
                continue
            if re.match(r"^###\s+", line):
                in_targets_sub = False
                continue
            if not in_targets_sub:
                stripped = line.strip()
                if stripped and not stripped.startswith("<!--"):
                    purpose_narrative_lines.append(stripped)

    purpose_text = " ".join(purpose_narrative_lines).strip()
    if "Purpose" in section_map:
        if len(purpose_text) < 20:
            errors.append(
                f"{rel_path}: `## Purpose` narrative must be at least 20 characters (found {len(purpose_text)})."
            )
        if PLACEHOLDER_RE.search(purpose_text):
            errors.append(f"{rel_path}: `## Purpose` must not contain placeholder text (TBD/TODO/FIXME/XXX).")

    code_targets, test_targets = _parse_targets(lines)
    # Deduplicate while preserving deterministic order
    code_targets_dedup = sorted(set(code_targets))
    test_targets_dedup = sorted(set(test_targets))

    if len(code_targets) != len(code_targets_dedup):
        errors.append(f"{rel_path}: duplicate `@generate` target entries found.")
    if len(test_targets) != len(test_targets_dedup):
        errors.append(f"{rel_path}: duplicate `@test` target entries found.")

    if not code_targets_dedup:
        errors.append(f"{rel_path}: must declare at least one `@generate` target under `### Targets`.")
    for tgt in code_targets_dedup:
        if not is_safe_rel_path(tgt):
            errors.append(f"{rel_path}: unsafe `@generate` target path `{tgt}`.")
        elif not is_managed_code(tgt, policy):
            allowed = ", ".join(policy.managed_code_dirs)
            errors.append(
                f"{rel_path}: `@generate` target `{tgt}` must be inside managed code dirs ({allowed}) "
                "and not exempt."
            )

    if policy.require_requirement_traceability and not test_targets_dedup:
        errors.append(f"{rel_path}: must declare at least one `@test` target under `### Targets`.")
    for tgt in test_targets_dedup:
        if not is_safe_rel_path(tgt):
            errors.append(f"{rel_path}: unsafe `@test` target path `{tgt}`.")
        elif not is_managed_test(tgt, policy):
            allowed = ", ".join(policy.managed_test_dirs)
            errors.append(
                f"{rel_path}: `@test` target `{tgt}` must be inside managed test dirs ({allowed}) "
                "and not exempt."
            )

    requirements: list[ParsedRequirement] = []
    if "Requirements" in section_map:
        requirements = _parse_requirements_from_section(section_map["Requirements"])
        if not requirements:
            errors.append(f"{rel_path}: `## Requirements` must contain at least one `### Requirement:` entry.")
        for req in requirements:
            if not req.req_id:
                errors.append(
                    f"{rel_path}:{req.line_no}: requirement `{req.header}` is missing a `[REQ-XXX]` ID."
                )
            body_text = " ".join(ln.strip() for ln in req.body_lines if ln.strip())
            if not RFC2119_RE.search(body_text):
                errors.append(
                    f"{rel_path}:{req.line_no}: requirement `{req.header}` body must include RFC 2119 `SHALL` or `MUST`."
                )
            if not req.scenarios:
                errors.append(
                    f"{rel_path}:{req.line_no}: requirement `{req.header}` must include at least one `#### Scenario:`."
                )
            for scen in req.scenarios:
                if not scen.has_when:
                    errors.append(
                        f"{rel_path}:{scen.line_no}: scenario `{scen.name}` is missing a `- **WHEN**` step."
                    )
                if not scen.has_then:
                    errors.append(
                        f"{rel_path}:{scen.line_no}: scenario `{scen.name}` is missing a `- **THEN**` step."
                    )

    return ParsedSpec(
        rel_path=rel_path,
        sha256=sha256_file(spec_path),
        purpose_text=purpose_text,
        code_targets=code_targets_dedup,
        test_targets=test_targets_dedup,
        requirements=requirements,
        h2_headings=h2_headings,
        errors=errors,
    )


def validate_delta_spec(root: Path, delta_path: Path) -> list[str]:
    rel_path = normalize_rel_path(delta_path.relative_to(root).as_posix())
    raw_lines = delta_path.read_text(encoding="utf-8").splitlines()
    lines = _strip_fenced_code_blocks(raw_lines)
    errors: list[str] = []

    h2_sections: list[tuple[str, list[tuple[int, str]]]] = []
    current_h2: str | None = None
    current_lines: list[tuple[int, str]] = []
    for line_no, line in lines:
        m = re.match(r"^##\s+(.*)$", line)
        if m:
            if current_h2 is not None:
                h2_sections.append((current_h2, current_lines))
            current_h2 = m.group(1).strip()
            current_lines = []
        elif current_h2 is not None:
            current_lines.append((line_no, line))
    if current_h2 is not None:
        h2_sections.append((current_h2, current_lines))

    if not h2_sections:
        errors.append(
            f"{rel_path}: delta spec must contain at least one valid OpenSpec delta heading "
            f"({', '.join(sorted(VALID_DELTA_HEADINGS))})."
        )
        return errors

    for heading, sec_lines in h2_sections:
        if heading not in VALID_DELTA_HEADINGS:
            errors.append(
                f"{rel_path}: invalid delta heading `## {heading}` "
                f"(allowed: {', '.join(sorted(VALID_DELTA_HEADINGS))})."
            )
            continue

        if heading in {"ADDED Requirements", "MODIFIED Requirements"}:
            reqs = _parse_requirements_from_section(sec_lines)
            if not reqs:
                errors.append(
                    f"{rel_path}: `## {heading}` must contain at least one `### Requirement:` entry."
                )
            for req in reqs:
                if not req.req_id:
                    errors.append(
                        f"{rel_path}:{req.line_no}: requirement `{req.header}` in `## {heading}` "
                        "is missing a `[REQ-XXX]` ID."
                    )
                body_text = " ".join(ln.strip() for ln in req.body_lines if ln.strip())
                if not RFC2119_RE.search(body_text):
                    errors.append(
                        f"{rel_path}:{req.line_no}: requirement `{req.header}` in `## {heading}` "
                        "body must include RFC 2119 `SHALL` or `MUST`."
                    )
                if not req.scenarios:
                    errors.append(
                        f"{rel_path}:{req.line_no}: requirement `{req.header}` in `## {heading}` "
                        "must include at least one `#### Scenario:`."
                    )
                for scen in req.scenarios:
                    if not scen.has_when:
                        errors.append(
                            f"{rel_path}:{scen.line_no}: scenario `{scen.name}` is missing a `- **WHEN**` step."
                        )
                    if not scen.has_then:
                        errors.append(
                            f"{rel_path}:{scen.line_no}: scenario `{scen.name}` is missing a `- **THEN**` step."
                        )

    return errors


def discover_canonical_specs(root: Path, policy: Policy) -> list[Path]:
    spec_root = root / policy.spec_dir
    if not spec_root.is_dir():
        return []
    return sorted(p for p in spec_root.rglob("spec.md") if p.is_file())


def discover_active_change_dirs(root: Path, policy: Policy) -> list[Path]:
    changes_root = root / policy.changes_dir
    archive_root = (root / policy.archive_dir).resolve()
    if not changes_root.is_dir():
        return []
    active: list[Path] = []
    for child in sorted(changes_root.iterdir()):
        if not child.is_dir():
            continue
        if child.resolve() == archive_root or child.name == "archive":
            continue
        if child.name.startswith("."):
            continue
        active.append(child)
    return active


def discover_delta_specs(root: Path, policy: Policy) -> list[Path]:
    deltas: list[Path] = []
    for change_dir in discover_active_change_dirs(root, policy):
        specs_dir = change_dir / "specs"
        if specs_dir.is_dir():
            deltas.extend(sorted(p for p in specs_dir.rglob("spec.md") if p.is_file()))
    return sorted(deltas)


def validate_all(root: Path, policy: Policy) -> ValidationResult:
    errors = validate_base_config(root, policy)
    specs: list[ParsedSpec] = []
    seen_req_ids: dict[str, str] = {}
    seen_targets: dict[str, str] = {}

    for spec_path in discover_canonical_specs(root, policy):
        parsed = parse_canonical_spec(root, spec_path, policy)
        specs.append(parsed)
        errors.extend(parsed.errors)

        for req in parsed.requirements:
            if req.req_id:
                if req.req_id in seen_req_ids:
                    errors.append(
                        f"Duplicate requirement ID `[{req.req_id}]` in `{parsed.rel_path}` "
                        f"(already defined in `{seen_req_ids[req.req_id]}`)."
                    )
                else:
                    seen_req_ids[req.req_id] = parsed.rel_path

        for tgt in parsed.code_targets + parsed.test_targets:
            if tgt in seen_targets:
                errors.append(
                    f"Target file `{tgt}` is claimed by both `{seen_targets[tgt]}` and `{parsed.rel_path}`."
                )
            else:
                seen_targets[tgt] = parsed.rel_path

    delta_paths = discover_delta_specs(root, policy)
    delta_rels: list[str] = []
    for delta_path in delta_paths:
        delta_rels.append(normalize_rel_path(delta_path.relative_to(root).as_posix()))
        errors.extend(validate_delta_spec(root, delta_path))

    return ValidationResult(specs=specs, delta_files=delta_rels, errors=errors)


def list_managed_files(root: Path, policy: Policy) -> tuple[list[str], list[str]]:
    """Return sorted repo-relative paths for all non-exempt code and test files."""
    code_files: set[str] = set()
    test_files: set[str] = set()

    for code_dir in policy.managed_code_dirs:
        base = root / code_dir
        if base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    rel = normalize_rel_path(path.relative_to(root).as_posix())
                    if "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
                        continue
                    if is_managed_code(rel, policy):
                        code_files.add(rel)

    for test_dir in policy.managed_test_dirs:
        base = root / test_dir
        if base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    rel = normalize_rel_path(path.relative_to(root).as_posix())
                    if "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
                        continue
                    if is_managed_test(rel, policy):
                        test_files.add(rel)

    return sorted(code_files), sorted(test_files)


def check_generated_header(
    root: Path, rel_path: str, expected_spec: str, policy: Policy
) -> str | None:
    if not policy.require_generated_header:
        return None
    full_path = root / rel_path
    if not full_path.is_file() or is_binary_file(full_path, policy):
        return None
    try:
        content = full_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Cannot read `{rel_path}` to verify generated header: {exc}"

    lines = content.splitlines()[: policy.generated_header_max_lines]
    marker = policy.generated_header_marker
    for line in lines:
        idx = line.find(marker)
        if idx != -1:
            after = line[idx + len(marker) :].strip()
            # Extract first path token before comments/dashes/punctuation
            token_match = re.match(r"([^\s,;)\]>\"']+|`[^`]+`)", after)
            found_spec = normalize_rel_path(token_match.group(1).strip("`")) if token_match else ""
            if found_spec == expected_spec:
                return None
            return (
                f"`{rel_path}` header points to `{found_spec or '(missing)'}`, "
                f"expected `{expected_spec}`."
            )

    return (
        f"`{rel_path}` is missing required header `{marker} {expected_spec}` "
        f"within its first {policy.generated_header_max_lines} lines."
    )


def find_traced_requirements(
    root: Path, rel_path: str, req_ids: Iterable[str], policy: Policy
) -> list[str]:
    full_path = root / rel_path
    if not full_path.is_file() or is_binary_file(full_path, policy):
        return []
    text = full_path.read_text(encoding="utf-8", errors="replace")
    traced: list[str] = []
    for req_id in sorted(set(req_ids)):
        pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(req_id)}(?![A-Za-z0-9_-])")
        if pattern.search(text):
            traced.append(req_id)
    return traced


def build_artifact_checks(
    root: Path, specs: list[ParsedSpec], policy: Policy
) -> tuple[list[str], dict[str, dict[str, object]]]:
    """Verify targets exist, headers match, no orphans exist, and requirements are traced."""
    errors: list[str] = []
    declared_code: set[str] = set()
    declared_test: set[str] = set()
    lock_specs: dict[str, dict[str, object]] = {}

    for spec in sorted(specs, key=lambda s: s.rel_path):
        req_ids = sorted({r.req_id for r in spec.requirements if r.req_id})
        code_entries: dict[str, dict[str, str]] = {}
        test_entries: dict[str, dict[str, object]] = {}
        spec_traced_reqs: set[str] = set()

        for tgt in spec.code_targets:
            declared_code.add(tgt)
            full = root / tgt
            if not full.is_file():
                errors.append(f"Spec `{spec.rel_path}` declares missing `@generate` file `{tgt}`.")
                continue
            header_err = check_generated_header(root, tgt, spec.rel_path, policy)
            if header_err:
                errors.append(header_err)
            code_entries[tgt] = {"sha256": sha256_file(full)}

        for tgt in spec.test_targets:
            declared_test.add(tgt)
            full = root / tgt
            if not full.is_file():
                errors.append(f"Spec `{spec.rel_path}` declares missing `@test` file `{tgt}`.")
                continue
            header_err = check_generated_header(root, tgt, spec.rel_path, policy)
            if header_err:
                errors.append(header_err)
            traced = find_traced_requirements(root, tgt, req_ids, policy)
            spec_traced_reqs.update(traced)
            test_entries[tgt] = {
                "sha256": sha256_file(full),
                "traced_requirements": traced,
            }

        if policy.require_requirement_traceability:
            untraced = sorted(set(req_ids) - spec_traced_reqs)
            for req_id in untraced:
                errors.append(
                    f"Requirement `[{req_id}]` in `{spec.rel_path}` is not referenced in any linked `@test` file."
                )

        lock_specs[spec.rel_path] = {
            "spec_sha256": spec.sha256,
            "requirements": req_ids,
            "code": code_entries,
            "tests": test_entries,
        }

    disk_code, disk_test = list_managed_files(root, policy)
    for orphan in sorted(set(disk_code) - declared_code):
        errors.append(
            f"Orphan generated code file `{orphan}` is not declared as `@generate` in any canonical spec."
        )
    for orphan in sorted(set(disk_test) - declared_test):
        errors.append(
            f"Orphan test file `{orphan}` is not declared as `@test` in any canonical spec."
        )

    return errors, lock_specs


def load_lockfile(root: Path, policy: Policy) -> tuple[dict[str, object] | None, list[str]]:
    lock_path = root / policy.lockfile
    if not lock_path.is_file():
        return None, [f"Missing lockfile `{policy.lockfile}`. Run `python3 scripts/spec_guard.py lock --agent <agent>`."]
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, [f"Invalid JSON in `{policy.lockfile}`: {exc}"]
    if not isinstance(data, dict) or not isinstance(data.get("specs"), dict):
        return None, [f"`{policy.lockfile}` must be a JSON object with a `specs` map."]
    return data, []


def validate_agent_name(name: str, policy: Policy) -> bool:
    return bool(name and re.match(policy.agent_name_pattern, name))


def compare_with_lockfile(
    lock_data: dict[str, object],
    current_specs: dict[str, dict[str, object]],
    policy: Policy,
) -> tuple[list[str], list[str]]:
    """Compare current specs/files with lockfile.

    Returns (code_drift_errors, spec_stale_errors).
    """
    locked_specs_raw = lock_data.get("specs", {})
    assert isinstance(locked_specs_raw, dict)
    locked_specs: dict[str, dict[str, object]] = {
        k: v for k, v in locked_specs_raw.items() if isinstance(v, dict)
    }

    code_errors: list[str] = []
    spec_errors: list[str] = []

    current_names = set(current_specs.keys())
    locked_names = set(locked_specs.keys())

    for added in sorted(current_names - locked_names):
        spec_errors.append(
            f"Canonical spec `{added}` is not locked in `{policy.lockfile}`."
        )
    for removed in sorted(locked_names - current_names):
        spec_errors.append(
            f"Locked spec `{removed}` no longer exists on disk (re-run lock after removing its generated files)."
        )

    for spec_path in sorted(current_names & locked_names):
        cur = current_specs[spec_path]
        lck = locked_specs[spec_path]

        if cur.get("spec_sha256") != lck.get("spec_sha256"):
            spec_errors.append(
                f"Spec `{spec_path}` has changed since `{policy.lockfile}` was last locked."
            )

        if cur.get("requirements") != lck.get("requirements"):
            spec_errors.append(
                f"Requirements in `{spec_path}` differ from `{policy.lockfile}`."
            )

        gen_by = lck.get("generated_by")
        if policy.require_agent_provenance and (not isinstance(gen_by, str) or not validate_agent_name(gen_by, policy)):
            code_errors.append(
                f"Locked spec `{spec_path}` has missing or invalid `generated_by` agent provenance."
            )

        cur_code = cur.get("code", {})
        lck_code = lck.get("code", {})
        assert isinstance(cur_code, dict) and isinstance(lck_code, dict)

        for path in sorted(set(cur_code.keys()) - set(lck_code.keys())):
            code_errors.append(
                f"Generated code file `{path}` for `{spec_path}` is not recorded in `{policy.lockfile}`."
            )
        for path in sorted(set(lck_code.keys()) - set(cur_code.keys())):
            code_errors.append(
                f"Locked code file `{path}` for `{spec_path}` is missing or removed from targets."
            )
        for path in sorted(set(cur_code.keys()) & set(lck_code.keys())):
            if cur_code[path].get("sha256") != lck_code[path].get("sha256"):
                code_errors.append(
                    f"Code file `{path}` has drifted from lockfile hash in `{policy.lockfile}` "
                    "(was it edited manually instead of regenerated and locked?)."
                )

        cur_tests = cur.get("tests", {})
        lck_tests = lck.get("tests", {})
        assert isinstance(cur_tests, dict) and isinstance(lck_tests, dict)

        for path in sorted(set(cur_tests.keys()) - set(lck_tests.keys())):
            code_errors.append(
                f"Test file `{path}` for `{spec_path}` is not recorded in `{policy.lockfile}`."
            )
        for path in sorted(set(lck_tests.keys()) - set(cur_tests.keys())):
            code_errors.append(
                f"Locked test file `{path}` for `{spec_path}` is missing or removed from targets."
            )
        for path in sorted(set(cur_tests.keys()) & set(lck_tests.keys())):
            if cur_tests[path].get("sha256") != lck_tests[path].get("sha256"):
                code_errors.append(
                    f"Test file `{path}` has drifted from lockfile hash in `{policy.lockfile}`."
                )

    return code_errors, spec_errors


def run_git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        text=True,
        capture_output=True,
        check=check,
    )


def parse_trailers(commit_message: str) -> dict[str, list[str]]:
    """Parse RFC-822-style git trailers from the final paragraph of a commit message."""
    lines = [ln.rstrip() for ln in commit_message.splitlines()]
    # Ignore comment lines starting with '#'
    lines = [ln for ln in lines if not ln.startswith("#")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return {}

    block: list[str] = []
    for ln in reversed(lines):
        if not ln.strip():
            break
        block.append(ln)
    block.reverse()

    trailers: dict[str, list[str]] = {}
    for ln in block:
        m = re.match(r"^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$", ln)
        if m:
            key = m.group(1).lower()
            val = m.group(2).strip()
            trailers.setdefault(key, []).append(val)
    return trailers


def _get_staged_files(root: Path) -> list[str]:
    proc = run_git(root, "diff", "--cached", "--name-only", "-z", check=False)
    if proc.returncode != 0:
        return []
    return sorted({normalize_rel_path(p) for p in proc.stdout.split("\0") if p})


def _get_unstaged_files(root: Path) -> list[str]:
    proc = run_git(root, "diff", "--name-only", "-z", check=False)
    if proc.returncode != 0:
        return []
    return sorted({normalize_rel_path(p) for p in proc.stdout.split("\0") if p})


def _is_watched_for_partial_stage(rel_path: str, policy: Policy) -> bool:
    return (
        is_managed_path(rel_path, policy)
        or is_under_dir(rel_path, policy.spec_dir)
        or normalize_rel_path(rel_path) == policy.lockfile
    )


def _get_commit_files(root: Path, commit_sha: str) -> list[str]:
    proc = run_git(
        root, "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", commit_sha, check=False
    )
    if proc.returncode != 0:
        return []
    return sorted({normalize_rel_path(p) for p in proc.stdout.split("\0") if p})


def _get_commit_message(root: Path, commit_sha: str) -> str:
    proc = run_git(root, "log", "-1", "--format=%B", commit_sha, check=False)
    return proc.stdout if proc.returncode == 0 else ""


def check_git_range(root: Path, base_ref: str, head_ref: str, policy: Policy) -> list[str]:
    errors: list[str] = []
    head = head_ref or "HEAD"
    base = "" if (not base_ref or base_ref == ZERO_SHA) else base_ref

    if base:
        rev_proc = run_git(root, "rev-list", f"{base}..{head}", check=False)
    else:
        rev_proc = run_git(root, "rev-list", head, check=False)

    if rev_proc.returncode != 0:
        return [f"Failed to list commits for range `{base or '(root)'}..{head}`: {rev_proc.stderr.strip()}"]

    commits = [c.strip() for c in rev_proc.stdout.splitlines() if c.strip()]
    if not commits:
        return []

    has_regen_reason = False
    range_touched_managed: set[str] = set()
    range_touched_specs: set[str] = set()

    for sha in commits:
        files = _get_commit_files(root, sha)
        managed_in_commit = [f for f in files if is_managed_path(f, policy)]
        specs_in_commit = [f for f in files if is_under_dir(f, policy.spec_dir)]
        range_touched_managed.update(managed_in_commit)
        range_touched_specs.update(specs_in_commit)

        msg = _get_commit_message(root, sha)
        trailers = parse_trailers(msg)
        short = sha[:8]

        gen_by_vals = trailers.get("generated-by", [])
        valid_agent = any(validate_agent_name(v, policy) for v in gen_by_vals)
        regen_vals = [v for v in trailers.get("spec-regenerate-reason", []) if v.strip()]

        if managed_in_commit and policy.require_agent_provenance and not valid_agent:
            errors.append(
                f"Commit `{short}` modifies managed files ({', '.join(managed_in_commit[:3])}"
                f"{'...' if len(managed_in_commit) > 3 else ''}) without a valid `Generated-By: <agent>` trailer."
            )

        if valid_agent and regen_vals:
            has_regen_reason = True

    if base:
        diff_proc = run_git(root, "diff", "--name-only", "-z", f"{base}..{head}", check=False)
        if diff_proc.returncode == 0:
            diff_files = [normalize_rel_path(p) for p in diff_proc.stdout.split("\0") if p]
            diff_managed = [f for f in diff_files if is_managed_path(f, policy)]
            diff_specs = [f for f in diff_files if is_under_dir(f, policy.spec_dir)]
        else:
            diff_managed = sorted(range_touched_managed)
            diff_specs = sorted(range_touched_specs)
    else:
        diff_managed = sorted(range_touched_managed)
        diff_specs = sorted(range_touched_specs)

    if diff_managed and policy.require_spec_change_with_code_change and not diff_specs and not has_regen_reason:
        errors.append(
            "Managed code/test files changed without any change under "
            f"`{policy.spec_dir}/`. Update the specification first, or (for pure bugfix "
            "regeneration) include a `Spec-Regenerate-Reason: <reason>` trailer alongside "
            "`Generated-By: <agent>`."
        )

    if diff_managed and policy.forbid_unarchived_changes_with_code_edits:
        active_changes = discover_active_change_dirs(root, policy)
        if active_changes:
            names = ", ".join(c.name for c in active_changes)
            errors.append(
                f"Active unarchived OpenSpec change(s) present alongside generated code edits: {names}. "
                f"Merge deltas into `{policy.spec_dir}/` and archive them under `{policy.archive_dir}/` first."
            )

    return errors


def cmd_validate(root: Path, _args: argparse.Namespace) -> int:
    policy = load_policy(root)
    result = validate_all(root, policy)
    if result.errors:
        print("OpenSpec validation FAILED:", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        f"Validation OK: {len(result.specs)} canonical spec(s), "
        f"{len(result.delta_files)} active delta spec(s)."
    )
    return 0


def cmd_lock(root: Path, args: argparse.Namespace) -> int:
    policy = load_policy(root)
    agent = args.agent.strip()
    if not validate_agent_name(agent, policy):
        print(
            f"ERROR: invalid agent name `{agent}` (must match `{policy.agent_name_pattern}`).",
            file=sys.stderr,
        )
        return 1

    result = validate_all(root, policy)
    if result.errors:
        print("Cannot lock: specification validation FAILED:", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    artifact_errors, lock_specs = build_artifact_checks(root, result.specs, policy)
    if artifact_errors:
        print("Cannot lock: artifact verification FAILED:", file=sys.stderr)
        for err in artifact_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    existing_specs: dict[str, dict[str, object]] = {}
    lock_path = root / policy.lockfile
    if lock_path.is_file():
        try:
            old_data = json.loads(lock_path.read_text(encoding="utf-8"))
            if isinstance(old_data, dict) and isinstance(old_data.get("specs"), dict):
                existing_specs = {
                    k: v for k, v in old_data["specs"].items() if isinstance(v, dict)
                }
        except json.JSONDecodeError:
            existing_specs = {}

    final_specs: dict[str, dict[str, object]] = {}
    for spec_rel, entry in sorted(lock_specs.items()):
        old_entry = existing_specs.get(spec_rel, {})
        # Preserve existing generated_by if nothing changed for this spec; otherwise record current agent.
        unchanged = (
            old_entry.get("spec_sha256") == entry.get("spec_sha256")
            and old_entry.get("code") == entry.get("code")
            and old_entry.get("tests") == entry.get("tests")
            and isinstance(old_entry.get("generated_by"), str)
            and validate_agent_name(str(old_entry.get("generated_by")), policy)
        )
        record: dict[str, object] = {
            "spec_sha256": entry["spec_sha256"],
            "requirements": entry["requirements"],
            "generated_by": old_entry["generated_by"] if unchanged else agent,
        }
        change_id = args.change_id.strip() if args.change_id else None
        if change_id and not unchanged:
            record["change_id"] = change_id
        elif unchanged and isinstance(old_entry.get("change_id"), str):
            record["change_id"] = old_entry["change_id"]
        record["code"] = entry["code"]
        record["tests"] = entry["tests"]
        final_specs[spec_rel] = record

    payload = {
        "schema_version": policy.schema_version,
        "specs": final_specs,
    }
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    code_count = sum(len(s["code"]) for s in final_specs.values() if isinstance(s["code"], dict))
    test_count = sum(len(s["tests"]) for s in final_specs.values() if isinstance(s["tests"], dict))
    print(
        f"Locked {len(final_specs)} spec(s), {code_count} code file(s), "
        f"{test_count} test file(s) -> {policy.lockfile} (agent={agent})."
    )
    return 0


def cmd_verify(root: Path, args: argparse.Namespace) -> int:
    policy = load_policy(root)
    errors: list[str] = []
    warnings: list[str] = []

    staged_managed: list[str] = []
    if args.staged:
        staged = _get_staged_files(root)
        unstaged = set(_get_unstaged_files(root))
        partial = sorted(f for f in staged if f in unstaged and _is_watched_for_partial_stage(f, policy))
        if partial:
            errors.append(
                "Partial staging detected on watched files (stage all edits before committing): "
                + ", ".join(partial)
            )

        staged_managed = [f for f in staged if is_managed_path(f, policy)]
        if staged_managed and policy.require_agent_provenance:
            spec_agent = os.environ.get("SPEC_AGENT", "").strip()
            if not spec_agent:
                errors.append(
                    "Direct edits to managed code/test files are blocked! "
                    "Developers edit specs under `openspec/`; only coding agents edit "
                    f"`{', '.join(policy.managed_code_dirs + policy.managed_test_dirs)}` "
                    "with `SPEC_AGENT=<agent-name>` exported."
                )
            elif not validate_agent_name(spec_agent, policy):
                errors.append(
                    f"Invalid `SPEC_AGENT` value `{spec_agent}` (must match `{policy.agent_name_pattern}`)."
                )

    result = validate_all(root, policy)
    errors.extend(result.errors)

    artifact_errors, current_specs = build_artifact_checks(root, result.specs, policy)
    spec_only_staged_mode = bool(args.staged and not staged_managed and not args.strict)

    if policy.require_spec_lock:
        lock_data, lock_errors = load_lockfile(root, policy)
        if lock_errors:
            errors.extend(lock_errors)
        else:
            assert lock_data is not None
            code_drift, spec_stale = compare_with_lockfile(lock_data, current_specs, policy)
            if spec_only_staged_mode:
                # In spec-only local commits, warn about newly edited/added specs waiting for
                # agent regeneration, while still failing if existing generated files drifted.
                if spec_stale:
                    warnings.extend(spec_stale)
                errors.extend(code_drift)
                # Filter artifact errors about missing new files or untraced reqs ONLY when
                # the spec itself is stale/new; keep orphan and header/existing-file drift errors.
                stale_spec_paths = {
                    s.rel_path
                    for s in result.specs
                    if s.rel_path not in lock_data.get("specs", {})
                    or lock_data.get("specs", {}).get(s.rel_path, {}).get("spec_sha256") != s.sha256
                }
                for err in artifact_errors:
                    is_expected_for_stale = any(
                        sp in err and ("declares missing" in err or "is not referenced in any linked" in err)
                        for sp in stale_spec_paths
                    )
                    if is_expected_for_stale:
                        warnings.append(err)
                    else:
                        errors.append(err)
            else:
                errors.extend(artifact_errors)
                errors.extend(code_drift)
                errors.extend(spec_stale)
    else:
        errors.extend(artifact_errors)

    if args.base_ref is not None or args.head_ref is not None:
        range_errors = check_git_range(root, args.base_ref or "", args.head_ref or "HEAD", policy)
        errors.extend(range_errors)

    if warnings:
        print("WARNING: Specification updates require agent regeneration before push/CI:", file=sys.stderr)
        for w in warnings:
            print(f"  ! {w}", file=sys.stderr)
        print(
            "  -> Run your coding agent with SPEC_AGENT=<agent-name>, regenerate code/tests, "
            "and run `python3 scripts/spec_guard.py lock --agent \"$SPEC_AGENT\"`.",
            file=sys.stderr,
        )

    if errors:
        print("Spec-as-Source verification FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    label = " (with pending spec regeneration warnings)" if warnings else ""
    print(f"Spec-as-Source verification OK{label}: {len(result.specs)} canonical spec(s).")
    return 0


def cmd_check_commit_msg(root: Path, args: argparse.Namespace) -> int:
    policy = load_policy(root)
    msg_path = Path(args.msg_file)
    if not msg_path.is_file():
        print(f"ERROR: commit message file not found: {msg_path}", file=sys.stderr)
        return 1

    staged = _get_staged_files(root)
    staged_managed = [f for f in staged if is_managed_path(f, policy)]
    if not staged_managed or not policy.require_agent_provenance:
        return 0

    msg = msg_path.read_text(encoding="utf-8", errors="replace")
    trailers = parse_trailers(msg)
    gen_by_vals = trailers.get("generated-by", [])
    if any(validate_agent_name(v, policy) for v in gen_by_vals):
        return 0

    print("ERROR: Commit modifies generated code/test files without a valid `Generated-By: <agent>` trailer.", file=sys.stderr)
    print(
        f"  Staged managed files: {', '.join(staged_managed[:5])}"
        f"{'...' if len(staged_managed) > 5 else ''}",
        file=sys.stderr,
    )
    print(
        "  Export SPEC_AGENT=<agent-name> when committing so `prepare-commit-msg` adds the trailer automatically.",
        file=sys.stderr,
    )
    return 1


def cmd_status(root: Path, _args: argparse.Namespace) -> int:
    policy = load_policy(root)
    result = validate_all(root, policy)
    lock_data, lock_errors = load_lockfile(root, policy)
    active_changes = discover_active_change_dirs(root, policy)

    hooks_proc = run_git(root, "config", "--get", "core.hooksPath", check=False)
    hooks_path = hooks_proc.stdout.strip() if hooks_proc.returncode == 0 else "(not configured)"

    code_count = 0
    test_count = 0
    drift_status = "OK"
    if lock_errors:
        drift_status = "MISSING/INVALID LOCKFILE"
    elif lock_data is not None:
        specs_map = lock_data.get("specs", {})
        if isinstance(specs_map, dict):
            code_count = sum(
                len(v.get("code", {})) for v in specs_map.values() if isinstance(v, dict)
            )
            test_count = sum(
                len(v.get("tests", {})) for v in specs_map.values() if isinstance(v, dict)
            )
        artifact_errs, current_specs = build_artifact_checks(root, result.specs, policy)
        code_drift, spec_stale = compare_with_lockfile(lock_data, current_specs, policy)
        if result.errors or artifact_errs or code_drift or spec_stale:
            drift_status = (
                f"DRIFT ({len(result.errors) + len(artifact_errs) + len(code_drift) + len(spec_stale)} issue(s))"
            )

    print("Spec-as-Source Status")
    print(f"  Canonical specs : {len(result.specs)}")
    print(f"  Locked code     : {code_count} file(s)")
    print(f"  Locked tests    : {test_count} file(s)")
    print(f"  Active changes  : {len(active_changes)}")
    print(f"  Git hooksPath   : {hooks_path}")
    print(f"  Sync status     : {drift_status}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Spec-as-Source enforcement engine for OpenSpec repositories."
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root directory (default: current directory).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate OpenSpec config, schema, canonical specs, and delta specs.")
    p_val.add_argument("--strict", action="store_true", help="Enable strict validation.")
    p_val.set_defaults(func=cmd_validate)

    p_lock = sub.add_parser("lock", help="Verify artifacts and regenerate openspec/spec-lock.json.")
    p_lock.add_argument("--agent", required=True, help="Coding agent identifier (e.g. claude-code, codex).")
    p_lock.add_argument("--change-id", default="", help="Optional archived change ID for provenance.")
    p_lock.set_defaults(func=cmd_lock)

    p_ver = sub.add_parser("verify", help="Verify specs, headers, lockfile sync, traceability, and git provenance.")
    p_ver.add_argument("--strict", action="store_true", help="Treat stale/unlocked specs as hard failures.")
    p_ver.add_argument("--staged", action="store_true", help="Pre-commit mode inspecting staged files and SPEC_AGENT.")
    p_ver.add_argument("--ci", action="store_true", help="CI mode marker.")
    p_ver.add_argument("--base-ref", default=None, help="Git base commit/ref for provenance range checks.")
    p_ver.add_argument("--head-ref", default=None, help="Git head commit/ref for provenance range checks.")
    p_ver.set_defaults(func=cmd_verify)

    p_msg = sub.add_parser("check-commit-msg", help="Verify commit message trailers for staged managed files.")
    p_msg.add_argument("msg_file", help="Path to commit message file.")
    p_msg.set_defaults(func=cmd_check_commit_msg)

    p_stat = sub.add_parser("status", help="Display repository Spec-as-Source sync status.")
    p_stat.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        return int(args.func(root, args))
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
