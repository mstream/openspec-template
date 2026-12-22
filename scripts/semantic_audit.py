#!/usr/bin/env python3
"""Optional LLM-powered semantic drift auditor for Spec-as-Source repositories.

Compares canonical OpenSpec specifications against their locked generated code,
tests, and git diff to catch semantic drift that deterministic hash checks cannot
detect (missing requirements, subtle contradictions, or unrequested behavior).

Uses only Python 3 stdlib (urllib.request) — no extra packages required.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ZERO_SHA = "0" * 40
MAX_FILE_CHARS = 24_000
MAX_DIFF_CHARS = 40_000
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-20250514"
DEFAULT_OPENAI_MODEL = "gpt-4o"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"

SYSTEM_PROMPT = """You are a strict Spec-as-Source semantic drift auditor.
Your job is to verify that generated implementation code and tests faithfully and completely satisfy the canonical OpenSpec specifications, without contradictions or unrequested behavior.

Respond with STRICT JSON only (no prose outside the JSON object) matching this schema:
{
  "status": "PASS" | "FAIL",
  "summary": "Concise 1-3 sentence verdict.",
  "missing_requirements": ["[REQ-XXX] explanation of missing or incomplete implementation/test"],
  "contradictions": ["[REQ-XXX] explanation of behavior that contradicts the spec"],
  "unrequested_behavior": ["explanation of significant undocumented behavior not justified by the spec"]
}

Rules:
- Use "FAIL" if ANY requirement is missing/untested, contradicted, or if there is material unrequested behavior.
- Use "PASS" only when implementation and tests align closely with every requirement and scenario.
- Keep findings concrete, citing requirement IDs and file paths.
"""


def _run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        text=True,
        capture_output=True,
        check=False,
    )


def _detect_provider(requested: str) -> tuple[str, str] | tuple[None, None]:
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if requested == "anthropic":
        return ("anthropic", anthropic_key) if anthropic_key else (None, None)
    if requested == "openai":
        return ("openai", openai_key) if openai_key else (None, None)
    if requested == "gemini":
        return ("gemini", gemini_key) if gemini_key else (None, None)
    if anthropic_key:
        return ("anthropic", anthropic_key)
    if openai_key:
        return ("openai", openai_key)
    if gemini_key:
        return ("gemini", gemini_key)
    return (None, None)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def _collect_context(
    root: Path,
    base_ref: str,
    head_ref: str,
    *,
    working_tree: bool = False,
) -> tuple[str, list[str]]:
    """Collect changed specs, associated locked code/tests, and diff."""
    policy_path = root / "openspec/spec-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8")) if policy_path.is_file() else {}
    spec_dir = str(policy.get("spec_dir", "openspec/specs")).rstrip("/")
    lockfile_rel = str(policy.get("lockfile", "openspec/spec-lock.json"))
    code_dirs = tuple(str(d).rstrip("/") for d in policy.get("managed_code_dirs", ["src"]))
    test_dirs = tuple(str(d).rstrip("/") for d in policy.get("managed_test_dirs", ["tests"]))

    base = "" if (not base_ref or base_ref == ZERO_SHA) else base_ref
    head = head_ref or "HEAD"

    if working_tree:
        untracked_proc = _run_git(
            root,
            "ls-files",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            spec_dir,
            *code_dirs,
            *test_dirs,
        )
        untracked_files = [p for p in untracked_proc.stdout.split("\0") if p] if untracked_proc.returncode == 0 else []
        if base:
            changed_proc = _run_git(root, "diff", "--name-only", "-z", base)
            diff_proc = _run_git(root, "diff", base, "--", spec_dir, *code_dirs, *test_dirs)
            tracked_changed = [p for p in changed_proc.stdout.split("\0") if p] if changed_proc.returncode == 0 else []
            changed_files = sorted(set(tracked_changed) | set(untracked_files))
            diff_text = diff_proc.stdout if diff_proc.returncode == 0 else ""
        else:
            tracked_proc = _run_git(root, "ls-files", "-z", "--", spec_dir, *code_dirs, *test_dirs)
            tracked_files = [p for p in tracked_proc.stdout.split("\0") if p] if tracked_proc.returncode == 0 else []
            changed_files = sorted(set(tracked_files) | set(untracked_files))
            diff_text = "(full working tree snapshot — no base ref provided)"
    elif base:
        changed_proc = _run_git(root, "diff", "--name-only", "-z", f"{base}..{head}")
        diff_proc = _run_git(root, "diff", f"{base}..{head}", "--", spec_dir, *code_dirs, *test_dirs)
        changed_files = [p for p in changed_proc.stdout.split("\0") if p] if changed_proc.returncode == 0 else []
        diff_text = diff_proc.stdout if diff_proc.returncode == 0 else ""
    else:
        changed_proc = _run_git(root, "ls-files", "-z", "--", spec_dir, *code_dirs, *test_dirs)
        changed_files = [p for p in changed_proc.stdout.split("\0") if p] if changed_proc.returncode == 0 else []
        diff_text = "(full repository snapshot — no base ref provided)"

    lock_path = root / lockfile_rel
    lock_specs: dict[str, dict[str, object]] = {}
    if lock_path.is_file():
        try:
            lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
            if isinstance(lock_data, dict) and isinstance(lock_data.get("specs"), dict):
                lock_specs = {
                    k: v for k, v in lock_data["specs"].items() if isinstance(v, dict)
                }
        except json.JSONDecodeError:
            lock_specs = {}

    relevant_specs: set[str] = set()
    changed_set = set(changed_files)
    for f in changed_files:
        if f.startswith(f"{spec_dir}/") and f.endswith("/spec.md"):
            relevant_specs.add(f)

    for spec_rel, entry in lock_specs.items():
        code_map = entry.get("code", {})
        test_map = entry.get("tests", {})
        owned_paths = set()
        if isinstance(code_map, dict):
            owned_paths.update(code_map.keys())
        if isinstance(test_map, dict):
            owned_paths.update(test_map.keys())
        if spec_rel in changed_set or (owned_paths & changed_set):
            relevant_specs.add(spec_rel)

    if not relevant_specs:
        return "", []

    parts: list[str] = ["## Git Diff (Scoped to Specs, Code, and Tests)", "```diff", _truncate(diff_text.strip(), MAX_DIFF_CHARS), "```", ""]
    for spec_rel in sorted(relevant_specs):
        spec_file = root / spec_rel
        if spec_file.is_file():
            parts.append(f"## Canonical Spec: `{spec_rel}`")
            parts.append("```markdown")
            parts.append(_truncate(spec_file.read_text(encoding="utf-8", errors="replace"), MAX_FILE_CHARS))
            parts.append("```")
            parts.append("")
        entry = lock_specs.get(spec_rel, {})
        for section_label, map_key in (("Generated Code", "code"), ("Generated Tests", "tests")):
            file_map = entry.get(map_key, {})
            if isinstance(file_map, dict):
                for file_rel in sorted(file_map.keys()):
                    fp = root / file_rel
                    if fp.is_file():
                        parts.append(f"## {section_label}: `{file_rel}`")
                        parts.append("```")
                        parts.append(_truncate(fp.read_text(encoding="utf-8", errors="replace"), MAX_FILE_CHARS))
                        parts.append("```")
                        parts.append("")

    return "\n".join(parts), sorted(relevant_specs)


def extract_json_payload(raw_text: str) -> dict[str, object]:
    """Parse JSON object from plain text or markdown-fenced LLM output."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end < start:
            raise ValueError("LLM response did not contain a JSON object.")
        candidate = text[start : end + 1]

    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("Parsed LLM response is not a JSON object.")

    status = str(parsed.get("status", "")).upper().strip()
    if status not in {"PASS", "FAIL"}:
        raise ValueError(f"Invalid audit status `{status}` (expected PASS or FAIL).")

    def _as_str_list(key: str) -> list[str]:
        val = parsed.get(key, [])
        if not isinstance(val, list):
            return [str(val)] if val else []
        return [str(item) for item in val if str(item).strip()]

    return {
        "status": status,
        "summary": str(parsed.get("summary", "")).strip(),
        "missing_requirements": _as_str_list("missing_requirements"),
        "contradictions": _as_str_list("contradictions"),
        "unrequested_behavior": _as_str_list("unrequested_behavior"),
    }


def render_markdown_report(
    result: dict[str, object],
    provider: str,
    model: str,
    specs_checked: list[str],
) -> str:
    status = str(result["status"])
    badge = "PASS" if status == "PASS" else "FAIL"
    lines = [
        f"## Spec-as-Source Semantic Drift Audit: **{badge}**",
        "",
        f"- **Provider / Model**: `{provider}` / `{model}`",
        f"- **Specs audited**: {', '.join(f'`{s}`' for s in specs_checked)}",
        f"- **Summary**: {result.get('summary') or '(none)'}",
        "",
    ]

    for heading, key in (
        ("Missing Requirements", "missing_requirements"),
        ("Contradictions", "contradictions"),
        ("Unrequested Behavior", "unrequested_behavior"),
    ):
        items = result.get(key, [])
        if isinstance(items, list) and items:
            lines.append(f"### {heading}")
            for item in items:
                lines.append(f"- {item}")
            lines.append("")

    if status == "PASS":
        lines.append("No semantic drift detected.")
    else:
        lines.append("Please update the specification or regenerate the affected code/tests to resolve the drift above.")

    return "\n".join(lines).strip() + "\n"


def call_anthropic(api_key: str, model: str, user_prompt: str) -> str:
    url = "https://api.anthropic.com/v1/messages"
    payload = {
        "model": model,
        "max_tokens": 2048,
        "temperature": 0,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    blocks = data.get("content", [])
    texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(texts)


def call_openai(api_key: str, model: str, user_prompt: str) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices", [])
    if not choices:
        raise ValueError("OpenAI response contained no choices.")
    return str(choices[0].get("message", {}).get("content", ""))


def call_gemini(api_key: str, model: str, user_prompt: str) -> str:
    model_id = model.strip().removeprefix("models/")
    if not model_id:
        raise ValueError("Gemini model name must not be empty.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model_id, safe='')}:generateContent"
    )
    payload = {
        "systemInstruction": {
            "parts": [{"text": SYSTEM_PROMPT}],
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_prompt}],
            }
        ],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates", [])
    if not candidates or not isinstance(candidates[0], dict):
        raise ValueError("Gemini response contained no candidates.")
    parts = candidates[0].get("content", {}).get("parts", [])
    texts = [
        p["text"]
        for p in parts
        if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
    ]
    if not texts:
        raise ValueError("Gemini response candidate contained no text parts.")
    return "\n".join(texts)


def _write_outputs(markdown: str, output_path: str | None) -> None:
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_file:
        with Path(summary_file).open("a", encoding="utf-8") as fh:
            fh.write("\n" + markdown + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Optional LLM semantic drift auditor.")
    parser.add_argument("--root", default=".", help="Repository root directory.")
    parser.add_argument("--base-ref", default="", help="Git base commit/ref.")
    parser.add_argument("--head-ref", default="HEAD", help="Git head commit/ref.")
    parser.add_argument(
        "--provider",
        choices=["auto", "anthropic", "openai", "gemini"],
        default="auto",
        help="LLM provider (default: auto-detect from API key env vars).",
    )
    parser.add_argument("--output-markdown", default="", help="Optional path to write Markdown report.")
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="Audit working tree changes (staged, unstaged, and untracked) instead of committed --head-ref.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Build context and print stats without calling API.")
    parser.add_argument("--require-key", action="store_true", help="Fail instead of skipping if no API key is set.")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    prompt_context, specs_checked = _collect_context(
        root,
        args.base_ref,
        args.head_ref,
        working_tree=args.working_tree,
    )

    if not specs_checked:
        msg = "Semantic drift audit skipped: no canonical specs or linked generated files changed.\n"
        print(msg.strip())
        _write_outputs(f"## Spec-as-Source Semantic Drift Audit: **SKIPPED**\n\n{msg}", args.output_markdown or None)
        return 0

    if args.dry_run:
        print(
            f"Dry run OK: {len(specs_checked)} spec(s) selected ({', '.join(specs_checked)}), "
            f"prompt length={len(prompt_context)} chars."
        )
        return 0

    provider, api_key = _detect_provider(args.provider)
    if not provider or not api_key:
        msg = (
            "Semantic drift audit skipped: none of `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY` is configured."
        )
        if args.require_key:
            print(f"ERROR: {msg}", file=sys.stderr)
            return 1
        print(msg)
        _write_outputs(f"## Spec-as-Source Semantic Drift Audit: **SKIPPED**\n\n{msg}\n", args.output_markdown or None)
        return 0

    if provider == "anthropic":
        model = os.environ.get("ANTHROPIC_MODEL", "").strip() or DEFAULT_ANTHROPIC_MODEL
        call_fn = call_anthropic
    elif provider == "openai":
        model = os.environ.get("OPENAI_MODEL", "").strip() or DEFAULT_OPENAI_MODEL
        call_fn = call_openai
    else:
        model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        call_fn = call_gemini

    try:
        raw_response = call_fn(api_key, model, prompt_context)
        parsed = extract_json_payload(raw_response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: Semantic drift audit failed during {provider} call/parse: {exc}", file=sys.stderr)
        return 1

    markdown = render_markdown_report(parsed, provider, model, specs_checked)
    print(markdown)
    _write_outputs(markdown, args.output_markdown or None)
    return 0 if parsed["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
