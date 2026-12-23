---
name: spec-sync-template
description: >-
  Checks and applies upstream Spec-as-Source template improvements configured in
  openspec/template-sync.json without overwriting project-specific config, specs, code,
  tests, or stack CI setup. Use when syncing a cloned project with template updates.
argument-hint: "[--check | --repo <url> | --branch <branch>]"
---

# Sync Upstream Spec-as-Source Template

Pull reusable workflow, hook, CLI, schema, and skill improvements from the upstream template configured in `openspec/template-sync.json` while keeping all project-owned files untouched.

## Guardrails
- Do NOT overwrite project-owned files (`openspec/config.yaml`, `openspec/spec-policy.json`, `openspec/specs/`, `openspec/changes/`, `openspec/spec-lock.json`, `src/`, `tests/`, `.gitignore`, `README.md`).
- Do NOT blindly overwrite `merge_carefully_paths` (especially `.github/workflows/spec-guard.yml`) — preserve stack runner images, toolchain setup, and custom test steps.
- Do NOT pass `--no-verify` to `git commit` or `git push`.

## Steps

1. **Inspect template sync configuration**:
   - Read `openspec/template-sync.json`.
   - If this repository IS the upstream template itself (same `origin` repo and empty `synced_commit`), stop and inform the user there is nothing to sync.

2. **Check for available upstream updates**:
   - Run:
     ```bash
     ./spec sync-template --check
     ```
   - If it reports `UP TO DATE`, inform the user and stop.

3. **Apply template-managed updates**:
   - Run:
     ```bash
     ./spec sync-template
     ```
   - This updates only `template_managed_paths` and records the new `synced_commit` in `openspec/template-sync.json`.

4. **Review `merge_carefully_paths` diffs**:
   - Inspect any unified diffs printed for `merge_carefully_paths` (such as `.github/workflows/spec-guard.yml`, `.github/pull_request_template.md`, `.gitattributes`, `.vscode/settings.json`).
   - Selectively merge reusable workflow improvements while keeping all project-specific stack customizations intact.

5. **Verify and summarize**:
   - Run `./spec check` to verify strict validation, guard unit tests, and project tests all pass.
   - Verify `git status` shows no unintended changes under `src/`, `tests/`, or `openspec/specs/`.
   - Summarize updated files, any carefully merged diffs, and remind the user to commit the sync changes cleanly.
