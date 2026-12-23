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
| 5. Semantic Drift Audit | Local `/spec-audit` (`./spec audit` + fresh read-only review subagent, **no API key required**) + optional CI `.github/workflows/spec-semantic-audit.yml` | Subtle semantic mismatches between spec intent and generated code/tests (mandatory locally before committing/pushing/PR; optional automated CI check when `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY` is set) |

---

## Quickstart

1. Click **Use this template** on GitHub to create your new repository, then clone it.
2. Run the one-line setup script to enable local git hooks and scaffold Antigravity workspace slash commands:
   ```bash
   ./spec init
   ```
   *(Runs `./scripts/setup.sh` and creates `.agents/skills/*/SKILL.md` for `/spec-bootstrap`, `/spec-draft`, `/spec-review`, `/spec-implement`, `/spec-refine`, `/spec-audit`, and `/spec-sync-template`.)*
3. *(Optional)* Install the OpenSpec CLI locally for interactive proposal/archive commands and local strict CLI validation:
   ```bash
   npm install -g @fission-ai/openspec@latest
   ```
4. *(Optional)* Configure your tech stack by running `/spec-bootstrap <your tech stack>` in Antigravity, or manually edit [`openspec/config.yaml`](openspec/config.yaml) and set `test_command` in [`openspec/spec-policy.json`](openspec/spec-policy.json):
   ```json
   "test_command": "pytest"
   ```
   (Examples: `"npm test"`, `"vitest run"`, `"go test ./..."`, `"cargo test"`.)
5. Verify everything passes out of the box:
   ```bash
   ./spec check
   ```

---

## Repository Layout

```text
├── spec                                       # Simplified workflow CLI orchestrating git, openspec, spec_guard, and tests
├── AGENTS.md                                  # Universal Spec-as-Source constitution for AI agents
├── .agents/skills/                            # Repo-level Antigravity slash commands (/spec-bootstrap, /spec-draft, /spec-review, /spec-implement, /spec-refine, /spec-audit, /spec-sync-template)
├── openspec/
│   ├── config.yaml                            # OpenSpec project config (uses `spec-as-source` schema)
│   ├── spec-policy.json                       # Machine-readable enforcement policy for spec_guard.py
│   ├── template-sync.json                     # Tracks upstream template commit & managed/merge-carefully paths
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
│   ├── configure-github-ruleset.py            # Configures/audits GitHub branch ruleset (strict up-to-date checks)
│   ├── run-tests.sh                           # Runs guard tests + configured project test command
│   ├── spec_cli.py                            # Implementation behind the ./spec workflow CLI
│   ├── spec_guard.py                          # Zero-dependency Spec-as-Source validator/locker/verifier
│   ├── semantic_audit.py                      # Optional zero-dependency LLM semantic drift auditor
│   └── tests/                                 # Automated unit & git-hook/CLI integration test suite
└── docs/WORKFLOW.md                           # Step-by-step developer and agent workflow guide
```

---

## Daily Workflow at a Glance

Use the simplified **`./spec`** CLI to orchestrate `git`, `openspec`, `scripts/spec_guard.py`, and `./scripts/run-tests.sh` in four commands:

```bash
./spec new user-greeting                       # Human: branch + scaffold change
./spec propose                                 # Human: validate + commit spec proposal
./spec audit                                   # Agent: validate + local read-only semantic drift audit (no API key)
./spec finish --agent claude-code              # Agent: archive + lock + verify + test + commit
./spec push                                    # Anyone: check + push branch with upstream
./spec sync-template --check                   # Anyone: check for upstream template improvements
```

Add `--dry-run` to preview the exact underlying commands without modifying anything, or run `./spec status` to see the next recommended step.

See [`docs/WORKFLOW.md`](docs/WORKFLOW.md) for the complete walkthrough, low-level command mappings, bugfix regeneration rules, Rebuild Test guide, and troubleshooting.

---

## Recommended GitHub Repository Settings

After creating a repository from this template, enable a **Branch Ruleset** (or Branch Protection) on `main`:

1. **Require a pull request before merging**
   - Enable **Require review from Code Owners** (update teams in [`.github/CODEOWNERS`](.github/CODEOWNERS)).
2. **Require status checks to pass before merging**
   - Add **`OpenSpec & Spec-as-Source Guard`** (from `.github/workflows/spec-guard.yml`).
   - Enable **Require branches to be up to date before merging** (`strict_required_status_checks_policy: true`) since `spec-guard.yml` runs on `pull_request` (and `workflow_dispatch`) rather than duplicating runs on `push: [main]`.
   - Optionally add **`Optional LLM Semantic Drift Audit`** once an API key secret is configured.
   - Automate or audit this ruleset with:
     ```bash
     ./scripts/configure-github-ruleset.py          # Create or update "Protect main"
     ./scripts/configure-github-ruleset.py --check  # Read-only compliance check
     ./scripts/setup.sh --configure-github-ruleset  # Run local setup + configure ruleset
     ```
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
# Simplified workflow CLI (recommended)
./spec init                                    # Enable local git hooks and scaffold Antigravity skills (--force / --no-agent-skills)
./spec status                                  # Show sync status and next recommended step
./spec new <change-id>                         # Create branch and scaffold a new change
./spec propose [change-id]                     # Validate and commit spec proposal (--canonical for main specs)
./spec finish --agent claude-code              # Agent: archive + lock + verify + test + commit
./spec audit                                   # Agent: validate + prepare local read-only semantic audit bundle (no API key)
./spec sync-template --check                   # Anyone: check for upstream template improvements
./spec check                                   # Anyone: validate + drift check + tests
./spec push                                    # Anyone: check + push branch with upstream
./spec rebuild                                 # Clear generated files in src/ and tests/ for the Rebuild Test

# Low-level commands (called under the hood by ./spec)
./scripts/setup.sh                                      # Enable local git hooks
python3 scripts/spec_guard.py status                    # Show sync & hooks status
python3 scripts/spec_guard.py validate --strict         # Validate config, schema, specs, deltas
python3 scripts/spec_guard.py lock --agent claude-code  # Regenerate openspec/spec-lock.json
python3 scripts/spec_guard.py verify --strict           # Full drift & integrity verification
./scripts/run-tests.sh                                  # Run guard tests + project tests
```
