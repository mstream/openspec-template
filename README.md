# OpenSpec Spec-as-Source Repository Template

A language-agnostic GitHub repository template combining **OpenSpec** with a **Tessl-inspired Spec-as-Source** workflow:

- **Specifications (`openspec/specs/`) are the single source of truth.**
- **Humans edit specifications only** (`openspec/**`, docs, and config).
- **Coding agents exclusively generate and edit code and tests** (`src/**`, `tests/**`).
- **Zero drift** is enforced continuously by **zero-dependency local git hooks** and **GitHub Actions CI** (plus an optional LLM semantic drift auditor).

---

## Five-Layer Drift Defense

| Layer | Mechanism | What It Prevents |
| --- | --- | --- |
| 1. Authoring & IDE Guard | `AGENTS.md`, `openspec/config.yaml`, custom `spec-as-source` schema, `.vscode/settings.json` (`files.readonlyInclude`), `.gitattributes` (`linguist-generated=true`) | Accidental manual edits, unguided agents, noisy PR diffs hiding spec changes |
| 2. Local Fast-Feedback Hooks | `.githooks/pre-commit`, `prepare-commit-msg`, `commit-msg`, `pre-push` | Direct human edits to `src/`/`tests/` (requires `SPEC_AGENT`), partial staging, missing `Generated-By:` trailers, pushing unlocked/drifted code |
| 3. Deterministic Integrity Engine | `scripts/spec_guard.py` + `openspec/spec-lock.json` (Python 3 stdlib, zero pip deps) | Hash drift, orphan files, missing/wrong `GENERATED FROM SPEC:` headers, invalid spec format, untraced `[REQ-XXX]` requirements, code edits without spec updates, unarchived changes |
| 4. CI Enforcement | `.github/workflows/spec-guard.yml` + `@fission-ai/openspec` strict CLI validation | Hook bypasses (`--no-verify`), cross-commit drift, schema regressions, failing test suites |
| 5. Optional Semantic Audit | `.github/workflows/spec-semantic-audit.yml` + `scripts/semantic_audit.py` | Subtle semantic mismatches between spec intent and generated code/tests (runs automatically when `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY` secret is set) |

---

## Quickstart

1. Click **Use this template** on GitHub to create your new repository, then clone it.
2. Run the one-line setup script to enable local git hooks:
   ```bash
   ./scripts/setup.sh
   ```
3. *(Optional)* Install the OpenSpec CLI locally for interactive proposal/archive commands and local strict CLI validation:
   ```bash
   npm install -g @fission-ai/openspec@latest
   ```
4. *(Optional)* Configure your language's test command in [`openspec/spec-policy.json`](openspec/spec-policy.json):
   ```json
   "test_command": "pytest"
   ```
   (Examples: `"npm test"`, `"vitest run"`, `"go test ./..."`, `"cargo test"`.)
5. Verify everything passes out of the box:
   ```bash
   python3 scripts/spec_guard.py verify --strict
   ./scripts/run-tests.sh
   ```

---

## Repository Layout

```text
├── AGENTS.md                                  # Universal Spec-as-Source constitution for AI agents
├── openspec/
│   ├── config.yaml                            # OpenSpec project config (uses `spec-as-source` schema)
│   ├── spec-policy.json                       # Machine-readable enforcement policy for spec_guard.py
│   ├── spec-lock.json                         # Deterministic SHA-256 lockfile binding specs <-> code <-> tests
│   ├── schemas/spec-as-source/
│   │   ├── schema.yaml                        # Custom OpenSpec workflow schema
│   │   └── templates/                         # Templates for proposal, delta spec, canonical spec, design, tasks
│   ├── specs/                                 # Canonical source-of-truth specs (`<capability>/spec.md`)
│   └── changes/                               # Active change proposals (must be archived when code ships)
│       └── archive/                           # Completed/archived changes
├── src/                                       # Agent-generated implementation code ONLY
├── tests/                                     # Agent-generated tests ONLY (must trace `[REQ-XXX]`)
├── .githooks/                                 # Native git hooks (enabled via `core.hooksPath`)
│   ├── pre-commit                             # Blocks human code edits, partial staging, drift
│   ├── prepare-commit-msg                     # Auto-appends `Generated-By: $SPEC_AGENT` trailer
│   ├── commit-msg                             # Requires `Generated-By:` when touching managed dirs
│   └── pre-push                               # Strict full verification + git range checks + OpenSpec CLI
├── .github/
│   ├── CODEOWNERS                             # Protects specs, policy, hooks, scripts, workflows
│   ├── pull_request_template.md               # Spec-as-Source PR checklist
│   └── workflows/
│       ├── spec-guard.yml                     # Required deterministic CI gate
│       └── spec-semantic-audit.yml            # Optional LLM semantic drift audit
├── .vscode/settings.json                      # Marks src/, tests/, and spec-lock.json read-only in VS Code
├── .gitattributes                             # Collapses generated diffs in GitHub PRs
├── scripts/
│   ├── setup.sh                               # Configures git hooks and verifies prerequisites
│   ├── run-tests.sh                           # Runs guard tests + configured project test command
│   ├── spec_guard.py                          # Zero-dependency Spec-as-Source validator/locker/verifier
│   ├── semantic_audit.py                      # Optional zero-dependency LLM semantic drift auditor
│   └── tests/test_spec_guard.py               # Automated unit & git-hook integration test suite
└── docs/WORKFLOW.md                           # Step-by-step developer and agent workflow guide
```

---

## Daily Workflow at a Glance

- **Developers** create or edit specs under `openspec/changes/` or `openspec/specs/`. Spec-only local commits succeed immediately (with a helpful reminder if a canonical spec is waiting for regeneration).
- **Coding agents** read `AGENTS.md` and `openspec/config.yaml`, export `SPEC_AGENT=<agent-name>`, generate `src/` and `tests/` with `GENERATED FROM SPEC:` headers and `[REQ-XXX]` test references, archive the change into `openspec/specs/`, lock with `python3 scripts/spec_guard.py lock --agent "$SPEC_AGENT"`, verify with `python3 scripts/spec_guard.py verify --strict`, and commit.

See [`docs/WORKFLOW.md`](docs/WORKFLOW.md) for the complete walkthrough, bugfix regeneration rules, Rebuild Test guide, and troubleshooting.

---

## Recommended GitHub Repository Settings

After creating a repository from this template, enable a **Branch Ruleset** (or Branch Protection) on `main`:

1. **Require a pull request before merging**
   - Enable **Require review from Code Owners** (update teams in [`.github/CODEOWNERS`](.github/CODEOWNERS)).
2. **Require status checks to pass before merging**
   - Add **`OpenSpec & Spec-as-Source Guard`** (from `.github/workflows/spec-guard.yml`).
   - Optionally add **`Optional LLM Semantic Drift Audit`** once an API key secret is configured.
3. **Prevent bypassing**
   - Disable direct pushes and force pushes to `main`.

---

## Enabling the Optional LLM Semantic Drift Audit

By default, `.github/workflows/spec-semantic-audit.yml` **skips cleanly** when no LLM API key is configured. To enable automated semantic checks on pull requests touching `openspec/specs/**`, `src/**`, or `tests/**`:

1. Open **Settings → Secrets and variables → Actions** in GitHub.
2. Add one of:
   - `ANTHROPIC_API_KEY` (optional variable/env override: `ANTHROPIC_MODEL`, default `claude-sonnet-4-20250514`),
   - `OPENAI_API_KEY` (optional variable/env override: `OPENAI_MODEL`, default `gpt-4o`), or
   - `GEMINI_API_KEY` (optional variable/env override: `GEMINI_MODEL`, default `gemini-3.8-flash`).
3. On subsequent PRs, the workflow audits changed specs against their locked code/tests, posts a summary comment, and fails the check if semantic drift is found.

---

## Common Commands

```bash
./scripts/setup.sh                                      # Enable local git hooks
python3 scripts/spec_guard.py status                    # Show sync & hooks status
python3 scripts/spec_guard.py validate --strict         # Validate config, schema, specs, deltas
python3 scripts/spec_guard.py lock --agent claude-code  # Regenerate openspec/spec-lock.json
python3 scripts/spec_guard.py verify --strict           # Full drift & integrity verification
./scripts/run-tests.sh                                  # Run guard tests + project tests
```
