# Application Worker Agents — System Design (v2.2 - Risk-Hardened)

## Overview
A multi-agent SDLC pipeline where each agent handles one role in the software development lifecycle. v2.2 incorporates risk mitigations from review: trust modes, Aider integration, git-based rollback, Docker sandboxing, lazy-load Context, universal Judge checklist, irreversibility guardrails, and per-run isolation.

---

## Phases at a Glance

| | Phase 1 — Core Pipeline (Enhanced) | Phase 2 — Production Ready |
|---|---|---|
| Orchestration | Python Loop + **HITL Gates** | Hatchet (durable, crash-safe) |
| Workspace Context | **Triage & Context Gatherer** | Nightly doc crawler + changelog watcher |
| Tools | **File I/O, Lint, Test Execution** | Vector DB / RAG Tools |
| LLM routing | LiteLLM | LiteLLM (unchanged) |
| Interface | CLI + Interactive Prompts | CLI + REST API + MCP server |
| Memory | Local Cache (stateless) | Mem0 + RAG vector DB |
| Observability | Print logs + **Cost Tracker** | LangFuse tracing |
| Authorization | Agent tool allowlists + command blocks | Cedar Policy per agent |

---

## Agent Roster (Updated)

| # | Agent | Role | Tools | HITL Required? |
|---|---|---|---|---|
| 0 | **Triage** | Scopes request (Feature vs. Patch) | `ls`, `grep` | **Yes** (Approve Scope) |
| 1 | **Context** | Maps existing code/dependencies | `read_file`, `tree` | No (Internal) |
| 2 | **PM** | Requirements & PRD generation | None | **Yes** (Approve PRD) |
| 3 | **Architect** | System design & Tech stack | None | **Yes** (Approve Design) |
| 4 | **UI/UX** | Design spec (if frontend) | Vision | **Yes** (Approve UI) |
| 5 | **Developer** | Code implementation / Diffs | `write_file`, `lint`, `compile` | **Yes** (Review Code) |
| 6 | **Tester** | Test plan & Execution | `run_test`, `request_permission` | **Yes** (Review Tests) |
| 7 | **Judge** | Automated Quality Gate | read-only artifacts + test results | No (Blocking Gate) |

---

## Pipeline Flow with HITL & Backtracking

```
feature_request
     │
     ▼
[0. Triage Agent] ──► (Feature/Patch?) ──► [HUMAN APPROVAL]
     │                                           │
     ▼                                           ▼
[1. Context Gatherer] (Reads existing repo)      │
     │                                           │
     ▼                                           ▼
[2. PM Agent] ───────► (prd.md) ─────────► [HUMAN APPROVAL] ──┐
     │                                           │            │
     ▼                                           ▼            │
[3. Architect] ───► (architecture.md) ───► [HUMAN APPROVAL] ──┤
     │                                           │            │
     ▼                                           ▼            │ (BACKTRACK)
[4. Designer] ────► (design_spec.md) ────► [HUMAN APPROVAL] ──┤
     │                                           │            │
     ▼                                           ▼            │
[5. Developer] ───► (Code/Diffs) ────────► [HUMAN APPROVAL] ──┤
     │                                           │            │
     ▼                                           ▼            │
[6. Tester] ──────► (test_plan/results) ─► [HUMAN APPROVAL] ──┘
     │
     ▼
[7. Final Judge] (E2E Consistency Check)
     │
     ▼
 ✅ DONE
```

---

## Key Architectural Enhancements

### 1. Tiered HITL (Human-in-the-loop) — *Mitigates HITL Fatigue*
HITL is configurable per-run via `--mode`:

| Mode | Gates At | Use When |
|---|---|---|
| `guided` | Every agent | First-time use, untrusted feature, learning the system |
| `assisted` | Architect + Developer + Tester only | Default for trusted projects |
| `dry-run` | Final Judge only | Quick prototyping, throwaway code |
| `auto` | Only on `needs_human` flags or budget alerts | CI/CD, batch jobs |

At any gate the user can:
*   `[A]pprove`: Proceed to next agent.
*   `[R]etry`: Send back to current agent with manual feedback.
*   `[B]acktrack`: Send back to a *previous* agent (e.g., Architect -> PM).
*   `[E]xit`: Kill the pipeline.

A `--remember-approvals` flag also learns "auto-approve PM for refactor tasks" type patterns to prevent rubber-stamping.

### 2. Mode-Specific Pipeline Routing
The **Triage Agent** does not only label the request. It chooses the minimum safe pipeline for the work:
*   **Patch/Bug Fix:** Triage -> Context -> Developer -> Tester -> Judge.
*   **Backend Feature:** Triage -> Context -> PM -> Architect -> Developer -> Tester -> Judge.
*   **Frontend Feature:** Triage -> Context -> PM -> Architect -> UI/UX -> Developer -> Tester -> Judge.
*   **Full Product Feature:** Use the complete pipeline with every HITL checkpoint.

### 3. Workspace Context & Secret Safety — *Mitigates Context Scaling*
The **Context Gatherer** uses a lazy, layered strategy so large repos don't blow the context window:

**Layer 1 — Always loaded (cheap):**
*   `tree -L 3` directory map (capped at ~200 entries)
*   Aider's `RepoMap` ctags output — compact symbol summary of the whole repo
*   `package.json` / `requirements.txt` / `pyproject.toml` / `go.mod` (whichever exist)
*   `README.md` head (first 100 lines)

**Layer 2 — Loaded on demand (via `read_file` tool):**
*   Full file contents fetched only when an agent requests them by path.
*   Hard cap: max 20 files per agent invocation; max 2000 lines per file (chunked otherwise).

**Layer 3 — Secret safety (always enforced):**
*   Respect `.gitignore` and skip ignored files by default.
*   Hard-deny patterns: `.env*`, `*.pem`, `*.key`, `credentials*`, `secrets*`, `id_rsa*`.
*   Regex-based secret redaction on file contents before LLM (AWS keys, JWT, generic `API_KEY=...`).
*   Redaction is logged so the user can spot false positives.

### 4. Backtrack Data Integrity — *Mitigates External-State Drift*
To prevent context contamination when moving backward (e.g., Developer -> PM):
*   **Artifact Versioning:** Upon every `[B]acktrack` command, the Orchestrator moves all current artifacts into a timestamped `artifacts/history/run_[N]/` directory.
*   **Git Reset:** The scratch branch is hard-reset to the commit corresponding to the backtrack target's last approved state. All Developer commits made after that point are dropped.
*   **Clean State:** The target agent and all subsequent agents start with a clean slate, receiving only the approved artifacts that precede the backtrack target.
*   **Invalidation:** Any code diffs or test plans generated *after* the backtrack point are marked as invalid and not read by the agents until regenerated.
*   **Irreversibility Guardrail:** Until the Judge passes, the Developer agent is **forbidden** from taking irreversible actions: no DB schema migrations executed, no external API calls with side effects, no package publishes, no destructive git operations on main. These are allowlist-blocked at the Docker sandbox level and additionally enforced by tool-level deny rules in the Developer's system prompt.

### 5. Developer Agent = Aider Wrapper — *Mitigates Diff Engine Fragility*
The Developer agent is built on top of the **Aider library** (`pip install aider-chat`) rather than a hand-rolled diff engine. This gives us, for free:
*   Search/replace blocks with fuzzy matching and whitespace recovery
*   Built-in linter feedback loop (`--auto-lint`)
*   Built-in test feedback loop (`--test-cmd`)
*   Auto-commit per change (enables git-based rollback)
*   Repo map via ctags (reused by Context Gatherer — see Enhancement 3)
*   LiteLLM routing already wired in Aider

```python
from aider.coders import Coder
from aider.models import Model

coder = Coder.create(
    main_model=Model("claude-sonnet-4-6"),
    fnames=files_to_edit,
    auto_commits=True,         # each change becomes a git commit
    auto_lint=True,
)
coder.run(developer_prompt)    # prompt scoped by PRD + architecture
```

### 5a. Git-Based Rollback — *Mitigates Missing Rollback Strategy*
The pipeline runs on a **scratch branch** created at startup: `agents/run-{timestamp}-{slug}`. The Developer's git commits land on this branch only.
*   On Judge `fail` → `git reset --hard <commit-before-developer>` reverts only the failed iteration.
*   On `[B]acktrack` → branch is reset to the commit corresponding to the target agent's last approved state.
*   On final pipeline success → branch is left for the user to review/merge to main themselves.
*   At no point does the pipeline touch `main` directly.

### 6. Automated "Sanity" Tools (Inside Docker Sandbox) — *Mitigates Tool Execution Without Sandboxing*
All shell execution (lint, compile, test, install) runs inside a **Docker container** bind-mounted to the scratch branch worktree.
*   Container image: project-local `Dockerfile.agents` (or fallback `python:3.12-slim` + `node:20`).
*   No network access by default. Allowlist for `pip install`, `npm install` via `request_permission`.
*   No host filesystem access outside the worktree.
*   Container is destroyed after each agent step — no persistent state across runs.
*   The Developer agent (via Aider) self-corrects up to 3 times on lint/test failures before HITL.

### 7. Test Policy & Permission Requests
The Tester agent has a specific escalation path for restricted environments:
*   **Allowlist:** Executes standard project commands (e.g., `npm test`, `pytest`).
*   **Request Permission Tool:** If a new library or non-standard command is needed, the Tester calls `request_permission(reason, command)`.
*   **HITL Pause:** The Orchestrator intercepts this and asks the Human for a one-time approval to run that specific command or install that dependency.

### 8. Structured Judge Gate (Reduced Context Burden) — *Mitigates Checklist Blind Spots*
To avoid context saturation and "hallucinated passes," the Judge operates in two passes against **two checklists**:
*   **Pass 1: Checklist Extraction:** The Judge reads the PRD and Business Rules to generate a **PRD-derived checklist** (JSON).
*   **Pass 1b: Universal Checklist:** A standing checklist always applied regardless of PRD, covering items the PRD typically misses:
    *   Security: no SQL injection, no `eval`/`exec` of user input, no hardcoded secrets, parameterized queries
    *   Reliability: error handling on I/O boundaries, no swallowed exceptions
    *   Accessibility (frontend only): semantic HTML, ARIA labels, keyboard navigation, WCAG AA contrast
    *   Performance: no obvious O(n²) on user data, no unbounded loops, pagination on list endpoints
    *   Maintainability: no dead code, no leftover debug prints, consistent naming
    *   Lives at `.agents/universal_checklist.md` — user-editable; updated as new categories emerge
*   **Pass 2: Atomic Verification:** The Judge checks each artifact against both checklists one item at a time.
*   **Outcomes:**
    *   `pass`: All checklist items verified.
    *   `warn`: Minor issues (e.g., style) requiring human waiver.
    *   `fail`: Violations of checklist/business rules. Routes back to the responsible agent.

### 9. Tool Permissions and Safety
Phase 1 uses simple allowlists. PM, Architect, UI/UX, and Judge are read-only. Developer/Tester write-access is scoped to the repo root.

### 10. Cost & Budget Controller
The orchestrator tracks cumulative `$USD`. Hard-pause at `$5.00`.

### 11. Per-Run Isolation — *Mitigates Concurrency Corruption*
Every pipeline invocation runs in its own isolated workspace; multiple `python run.py` invocations can run concurrently without corrupting shared state.
*   **Run ID:** Each run gets `run_id = {timestamp}_{slug}_{uuid4_short}`.
*   **Workspace:** Artifacts live in `.agents/runs/{run_id}/artifacts/` (not the shared `artifacts/` folder).
*   **Git branch:** Scratch branch `agents/{run_id}` per run.
*   **Docker container:** Container name namespaced by `run_id`.
*   **Lockfile:** A coarse `.agents/.lock` prevents the global config / universal checklist from being mutated mid-run.
*   **Symlink for convenience:** `.agents/artifacts/` is a symlink to the most recent run's artifacts directory so the user always sees the latest by default.

---

## Invocation Guide — How You'll Use This Framework

### Install once, use everywhere

The framework is a globally installed Python package. Each project keeps its own `.agents/` config and run history. You install the framework once and upgrade it independently of any project.

```bash
# One-time install (later: PyPI; during dev: editable install from the repo)
pip install agentic-sdlc
# or during development:
pip install -e /path/to/agents-framework
```

After install, a single command is exposed: `agents`.

### First-time setup in a project

```bash
cd ~/code/my-app
agents init                     # creates .agents/ scaffolding
```

`agents init` creates:
- `.agents/config.yaml`         — model assignments, budget, sandbox config
- `.agents/business_rules.md`   — empty stub for project-specific rules
- `.agents/universal_checklist.md` — copied from framework defaults; user-editable
- `.agents/Dockerfile.agents`   — sandbox image stub
- `.agents/runs/`               — empty; populated per run
- `.agents/.gitignore`          — ignores `runs/` by default (artifacts are local-only unless user opts in)

### Daily commands

```bash
agents run "add Google OAuth login"           # start a new pipeline run
agents run "fix the date bug in invoice.py" --mode assisted
agents run "..." --mode auto --budget 10      # non-interactive, $10 cap

agents status                                  # last run's state + current step
agents status <run_id>                         # specific run

agents resume <run_id>                         # continue a paused/needs_human run
agents backtrack <run_id> --to architect      # rewind a finished/paused run

agents artifacts <run_id>                     # list artifacts produced
agents artifact <run_id> prd                  # print prd.md to stdout
agents diff <run_id>                          # show the git diff on the scratch branch

agents list-runs                              # last 20 runs in this project
agents config                                 # opens .agents/config.yaml in $EDITOR
agents checklist                              # opens universal_checklist.md in $EDITOR

agents doctor                                 # health check: LiteLLM up? Docker? API keys?
```

### Invocation modes (already defined in Tiered HITL)

| Flag | Behavior | Use case |
|---|---|---|
| `--mode guided` | Pauses at every agent | First run on a project; trust calibration |
| `--mode assisted` *(default)* | Pauses at Architect + Developer + Tester | Daily use |
| `--mode dry-run` | Pauses only at Final Judge | Throwaway prototyping |
| `--mode auto` | No interactive pauses; respects `needs_human` flags only | CI/CD, batch jobs |

### Integration scenarios

**1. Direct terminal use** *(primary)*
```bash
cd ~/code/my-app && agents run "..."
```

**2. From inside Claude Code (or any LLM CLI)**
Use the `!` shell prefix; the framework runs as a subprocess and its output enters the conversation.
```
! agents run "implement the feature we discussed" --mode auto
```

**3. From a script / CI**
```bash
#!/bin/bash
agents run "$FEATURE_DESCRIPTION" --mode auto --budget 5 --json > result.json
echo "exit_code=$?"
```
`--json` switches all output to structured JSON so scripts can parse `run_id`, `status`, `artifacts[]`, `judge_verdict`, `total_cost_usd`.

**4. From an editor (VS Code task, etc.)**
A user-defined `tasks.json` entry pointing at `agents run "${input:feature}"` covers most editors without needing an extension.

**5. Phase 2 only — REST / MCP**
Once Phase 2 ships, the same Hatchet pipeline is also reachable via:
- `POST http://localhost:8000/pipeline/run` (REST)
- The `run_pipeline` tool inside Claude Code / Cursor / Gemini (MCP)

### What happens when you press Enter

1. `agents` reads `.agents/config.yaml` from the current directory (walks up to find it).
2. Generates `run_id = {timestamp}_{slug}_{uuid4_short}`.
3. Creates scratch branch `agents/{run_id}` and isolated workspace `.agents/runs/{run_id}/`.
4. Spins up the Docker sandbox.
5. Triage agent runs → asks human to confirm scope (in `guided`/`assisted` mode).
6. Pipeline proceeds; each gate prints the artifact and waits for `[A]/[R]/[B]/[E]`.
7. On `[E]xit` or `needs_human` → state saved to `.agents/runs/{run_id}/meta.json`. Resume with `agents resume <run_id>`.
8. On success → Final Judge prints summary; scratch branch is left for you to review and merge.
9. On budget exhaustion → hard-pause with `needs_human` prompt.

### Files the framework never touches without permission

- `main` / `master` branch (only the scratch branch sees writes)
- `.env`, `*.pem`, `*.key`, `credentials*`, `secrets*` (Context Gatherer hard-deny)
- Any file outside the project root (Docker bind-mount enforces this)
- Any network endpoint outside `localhost` (Docker `--network none` default)

---

## Phase 1 Implementation Priority

### Phase 1a — Walking Skeleton ✅ COMPLETE
1.  [x] **LiteLLM proxy:** `llm_client.py` routes via LiteLLM (Anthropic/OpenAI/Gemini/Ollama).
2.  [x] **Envelope + LLM client:** `envelope.py` model, `llm_client.py` wrapper.
3.  [x] **Orchestrator v0:** Sequential loop with per-step + E2E Judge.
4.  [x] **All 6 agents (minimal):** System prompts + whole-file writes.
5.  [x] **Judge v1:** Single-pass evaluation (now upgraded — see 16).
6.  [x] **CLI v0:** `agents run "feature"` → produces artifacts.
7.  [x] **End-to-end smoke test:** Mocked-LLM pipeline test green.

### Phase 1b — Risk Mitigations ✅ COMPLETE
8.  [x] **Per-run isolation:** `runs/{run_id}/` workspaces + `.lock` + `meta.json` + resume.
9.  [x] **Git ops:** `git_ops.py` scratch branch, commit-per-step, hard-reset on fail / backtrack.
10. [x] **Code-to-disk:** Developer writes real files via `code_writer.py` (inline backend).
        Optional `aider` backend behind a config flag; falls back to inline if not installed.
11. [x] **Sandbox:** `sandbox.py` Docker backend + Local subprocess fallback (`make_sandbox`).
12. [x] **Context Gatherer:** `context_manager.py` tree/manifests/symbol-index + lazy `read_file`
        + secret redaction + hard-deny + path jail.
13. [x] **Triage agent:** `triage.py` routes patch / backend / frontend / full.
14. [x] **HITL tiers:** `--mode {guided|assisted|dry-run|auto}` gates in `hitl.py` (A/R/B/E).
15. [x] **Backtrack:** Artifact versioning to `history/` + git reset to target agent's state.
16. [x] **Two-pass Judge + universal checklist:** Checklist Extraction + Atomic Verification, with `warn`.
17. [x] **Tester `request_permission` tool:** Sandbox `CommandPolicy` + HITL permission interceptor.
18. [x] **Budget controller:** `budget.py` per-run `$USD` tracker, warn threshold + hard-pause.
19. [x] **Irreversibility guardrails:** Sandbox deny-list blocks migrations/publishes/destructive git.

> Notes: the `aider` and `docker` integrations are wired as **optional backends** — the tool
> works out of the box with the inline code-writer and a local sandbox, and transparently
> upgrades when `aider-chat` / Docker are present. Phase 2 (Hatchet, RAG, REST/MCP, Mem0,
> LangFuse, Cedar) is not yet started.

---

## File Structure (v2.2)

```
.agents/
├── config.yaml              # Budget, model mapping, HITL mode, sandbox config
├── business_rules.md        # Global constraints (per-project)
├── universal_checklist.md   # Standing Judge checklist (security/a11y/perf/etc.)
├── Dockerfile.agents        # Sandbox image for tool execution
├── .lock                    # Lockfile preventing concurrent config mutation
│
├── artifacts/ -> runs/<latest>/artifacts/   # symlink to most recent run
│
└── runs/
    └── {timestamp}_{slug}_{uuid}/           # per-run isolated workspace
        ├── artifacts/                       # active artifacts for this run
        │   ├── prd.md
        │   ├── architecture.md
        │   ├── design_spec.md
        │   ├── implementation.md
        │   ├── test_plan.md
        │   ├── judge_step_*.md
        │   └── judge_e2e.md
        ├── history/                         # versioned artifacts from backtracks
        │   ├── run_1/
        │   └── run_2/
        ├── meta.json                        # run_id, branch, mode, budget so far
        └── trace.log                        # plain-text trace of every gate decision

src/
├── run.py                   # CLI entry: `python -m run "feature request" [--mode]`
├── orchestrator.py          # State machine: routing, HITL gates, backtrack, git reset
├── context_manager.py       # Lazy repo crawler + Aider RepoMap + secret redaction
├── sandbox.py               # Docker container lifecycle + allowlist enforcement
├── git_ops.py               # Scratch branch creation, reset, backtrack
├── budget.py                # Per-run LiteLLM cost tracker + hard-pause
├── hitl.py                  # Tiered approval gates (guided/assisted/dry-run/auto)
├── llm_client.py            # LiteLLM wrapper
├── envelope.py              # MessageEnvelope dataclass
│
└── agents/
    ├── triage.py            # Mode-routes the pipeline
    ├── context.py           # Reads repo via context_manager
    ├── pm.py
    ├── architect.py
    ├── uiux_designer.py     # Conditional (frontend only)
    ├── developer.py         # Thin wrapper over aider.coders.Coder
    ├── tester.py            # Uses request_permission tool
    └── judge.py             # 2-pass logic + universal checklist
```
