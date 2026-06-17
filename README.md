<div align="center">

# ASDLC-flow

### A multi-agent pipeline that turns a one-line feature request into a PRD, architecture, design, working code on a git branch, and tests — reviewed by an impartial AI Judge at every step.

[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-Phase%201b%20%C2%B7%20usable-success.svg)](#roadmap)
[![Tests](https://img.shields.io/badge/tests-58%20passing-brightgreen.svg)](#development)

</div>

---

`ASDLC-flow` runs a team of specialized AI agents through the software development
lifecycle. You describe what you want; **Triage** scopes it and picks the minimal
safe pipeline, then **PM → Architect → UI/UX → Developer → Tester** each do their
part, with an impartial two-pass **Judge** gating every step. The Developer's code
is written to disk and committed on an isolated git branch — your `main` is never
touched. You stay in control through tiered human-in-the-loop checkpoints.

It is provider-agnostic: built on [LiteLLM](https://github.com/BerriAI/litellm), so
you can assign a different model (Anthropic, OpenAI, Gemini, Ollama, …) to each agent.

> **Status — Phase 1b (risk-hardened, ready for user testing).** Runs end-to-end with
> git isolation, sandboxed test execution, human gates, secret redaction, and budget
> control. Phase 2 (durable orchestration, RAG, REST/MCP) is on the [roadmap](#roadmap).

## Contents

- [Why](#why) · [Features](#features) · [How it works](#how-it-works) · [Install](#install)
- [Quickstart](#quickstart) · [Configuration](#configuration) · [Commands](#commands)
- [Safety model](#safety-model) · [Artifacts](#artifacts) · [Development](#development)
- [Project layout](#project-layout) · [Roadmap](#roadmap) · [License](#license)

## Why

LLM coding assistants are great at writing a function but weak at the *process*
around it — clarifying requirements, designing before coding, testing what was
built, and reviewing the whole thing for consistency. ASDLC-flow encodes that
process as a pipeline of role-specialized agents with:

- **Separation of concerns** — each agent has one job and one rubric.
- **An impartial reviewer** — a Judge that checks every artifact against a
  PRD-derived checklist *and* a standing universal checklist, and can send work back.
- **Guardrails by default** — git isolation, a command sandbox, secret redaction,
  and a hard budget cap, so an autonomous run can't quietly do something irreversible.
- **A human in the loop, tunably** — from "approve every step" to "fully autonomous."

## Features

| | |
|---|---|
| **Triage routing** | Classifies the request (patch / backend / frontend / full) and runs only the agents that are needed. |
| **Two-pass Judge** | Pass 1 extracts a PRD-specific checklist; Pass 2 verifies each artifact against it plus a universal security/reliability/perf/a11y checklist. Verdicts: `pass` / `warn` / `fail`. |
| **Code that lands on disk** | The Developer writes real files into the worktree (path-jailed) and commits them per step. |
| **Git isolation + backtrack** | Every run is a scratch branch off `HEAD`; failures hard-reset, and you can rewind to any earlier agent. `main` is never written. |
| **Tiered HITL** | `guided` / `assisted` / `dry-run` / `auto`. At each gate: **A**pprove / **R**etry / **B**acktrack / **E**xit. |
| **Sandboxed execution** | Lint/test runs in Docker when available, else a jailed local subprocess. A command policy blocks installs (needs permission) and irreversible operations (denied). |
| **Secret-safe context** | Agents see a redacted, lazy view of the repo; `.env`/keys/credentials are hard-denied and never sent to a model. |
| **Budget control** | Per-run USD tracking with a warn threshold and a hard pause. |
| **Per-run isolation + resume** | Each run is its own workspace with a `meta.json`; pause and `resume` later. |
| **Provider-agnostic** | Per-agent model assignment via LiteLLM (Anthropic, OpenAI, Gemini, Ollama, …). |

## How it works

```
        feature request
              │
        ┌─────▼─────┐
        │  Triage   │  scopes → patch / backend / frontend / full
        └─────┬─────┘
              │   (workspace context: tree, manifests, symbols — secret-redacted)
   ┌──────────┼───────────────────────────────────────────────┐
   ▼          ▼            ▼            ▼            ▼
 ┌────┐   ┌─────────┐  ┌───────┐   ┌──────────┐  ┌────────┐
 │ PM │──▶│Architect│─▶│ UI/UX │──▶│Developer │─▶│ Tester │
 └─┬──┘   └────┬────┘  └───┬───┘   └────┬─────┘  └───┬────┘
   │           │           │            │            │
   ▼           ▼           ▼            ▼            ▼        each step:
 ╔═══════════════════════════════════════════════════╗      • step Judge (pass/warn/fail)
 ║         Judge  +  HITL gate  +  git commit         ║      • optional human gate
 ╚═══════════════════════════════════════════════════╝      • commit on scratch branch
              │
        ┌─────▼─────┐
        │ E2E Judge │  end-to-end consistency review
        └─────┬─────┘
              ▼
        scratch branch  agents/{run_id}   →  you review & merge
```

On a step failure the responsible agent retries (bounded); if it still can't pass,
the run pauses for a human. The E2E Judge can route back to a specific agent for one
more pass. Nothing reaches `main` — the run leaves a branch for you to review.

## Install

> **Heads-up:** create the virtualenv **outside** any cloud-synced folder
> (iCloud Drive, Dropbox, OneDrive). Sync daemons can evict installed package files
> from a `.venv` and corrupt the environment.

Requires Python 3.11+. Git is recommended (for branch isolation); Docker is optional
(for a stronger sandbox).

```bash
git clone https://github.com/ksingl21/ASDLC-flow.git
cd ASDLC-flow

# Recommended: uv (https://github.com/astral-sh/uv)
uv venv && uv pip install -e .

# Or plain pip
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

Set whichever provider keys you use — LiteLLM reads them from the environment:

```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
export GEMINI_API_KEY=...
```

## Quickstart

```bash
cd ~/code/your-project          # the repo you want to build in
agents init                     # scaffold .agents/ (config, checklists, .gitignore)
$EDITOR .agents/config.yaml     # set a model for each agent
agents doctor                   # sanity-check the environment

agents run "add Google OAuth login"
```

The run produces artifacts under `.agents/runs/<run_id>/` and, if the project is a
git repo, a scratch branch `agents/<run_id>` with the Developer's commits for you to
review and merge.

## Configuration

`agents init` writes `.agents/config.yaml`. Models use LiteLLM naming
(`anthropic/claude-sonnet-4-5`, `openai/gpt-4o`, `gemini/gemini-1.5-pro`,
`ollama/llama3`, …). Mix providers freely:

```yaml
agents:
  pm:            { model: "anthropic/claude-sonnet-4-5", temperature: 0.3 }
  architect:     { model: "anthropic/claude-opus-4-7" }
  uiux_designer: { model: "anthropic/claude-sonnet-4-5", enabled: auto }   # auto | always | never
  developer:     { model: "anthropic/claude-sonnet-4-5", backend: inline, apply_to_disk: true }
  tester:        { model: "anthropic/claude-haiku-4-5" }
  judge:         { model: "anthropic/claude-opus-4-7", temperature: 0.0 }

hitl:    { mode: assisted }        # guided | assisted | dry-run | auto
triage:  { enabled: true }
git:     { enabled: true, branch_prefix: agents }
sandbox: { backend: auto, network: false, timeout_seconds: 300 }   # auto | docker | local | none
budget:  { max_usd_per_run: 5.00, warn_usd: 3.00 }
```

Project-specific rules live in `.agents/business_rules.md`; the Judge's standing
checklist lives in `.agents/universal_checklist.md` — both are yours to edit.

## Commands

```bash
agents run "<feature>" [--mode MODE] [--budget USD] [--json]
agents resume <run_id>                  # continue a paused/exited run
agents backtrack <run_id> --to architect# rewind and re-run from an agent
agents status [run_id]                  # run state + step progress
agents diff <run_id>                    # git diff on the scratch branch
agents artifacts <run_id>               # list artifacts
agents artifact <run_id> prd            # print one artifact
agents list-runs                        # recent runs
agents checklist | agents config        # open the checklist / config in $EDITOR
agents doctor                           # environment health check
```

**HITL modes:** `guided` pauses at every agent, `assisted` (default) pauses at
Architect/Developer/Tester, `dry-run` pauses only at the final review, `auto` never
pauses (honoring `needs_human` flags and the budget). `--json` emits a
machine-readable result for scripting/CI.

## Safety model

- **`main` is never written.** All work happens on a scratch branch; you choose what
  to merge.
- **Secret-safe context.** `.env`, `*.pem`, `*.key`, `credentials*`, `secrets*`,
  `id_rsa*` are hard-denied; AWS keys, JWTs, and `KEY=...` assignments are redacted
  before any content reaches a model (redactions are logged).
- **Command policy.** Lint/test commands are allow-listed; installs require explicit
  permission; irreversible/destructive operations (migrations, publishes, `rm -rf`,
  `git push`, …) are denied outright.
- **Path jail.** Code is written only inside the project root — no absolute paths, no
  `..` escapes.
- **Budget cap.** A hard USD ceiling pauses the run before it overspends.

## Artifacts

Each run lands in `.agents/runs/<run_id>/`:

| File | Producer |
|---|---|
| `triage.md` | Triage |
| `prd.md` | PM |
| `architecture.md` | Architect |
| `design_spec.md` | UI/UX Designer *(frontend only)* |
| `implementation.md` | Developer *(code is also written to the worktree)* |
| `test_plan.md` | Tester |
| `judge_checklist.json`, `judge_step_*.md`, `judge_e2e.md` | Judge |
| `test_results.md` | Sandbox *(when a test command is detected)* |
| `meta.json` | run status, route, mode, per-step git commits, redactions, cost |

A symlink at `.agents/artifacts/` always points to the most recent run.

## Development

The test suite uses mocked LLM responses — no API keys, no provider spend.

```bash
PYTHONPATH=src:. python -m unittest discover -v
```

## Project layout

```
src/agentic_sdlc/
├── cli.py             # typer commands (run/resume/backtrack/status/diff/…)
├── config.py          # YAML → typed Config (agents, hitl, git, sandbox, triage, …)
├── envelope.py        # MessageEnvelope + Status(pass/warn/fail) + PermissionRequest
├── llm_client.py      # LiteLLM wrapper
├── orchestrator.py    # driver: triage routing, HITL gates, git, backtrack, resume, e2e
├── budget.py          # per-run cost controller (warn + hard-pause)
├── git_ops.py         # scratch branch / commit / reset / diff
├── context_manager.py # secret-redacted, lazy workspace context
├── sandbox.py         # Docker/Local backends + CommandPolicy (allow/deny/permission)
├── hitl.py            # tiered approval gates
├── code_writer.py     # implementation.md → real files on disk (path-jailed)
└── agents/
    ├── base.py  pm.py  architect.py  uiux_designer.py
    ├── developer.py  tester.py  judge.py  triage.py
```

## Roadmap

- **Phase 1a — Walking skeleton** ✅ — sequential pipeline, per-step + E2E Judge, CLI.
- **Phase 1b — Risk-hardened** ✅ *(current)* — triage routing, tiered HITL, git
  isolation + backtrack, two-pass Judge, code-to-disk, sandbox, secret-redacted
  context, budget control, per-run isolation + resume.
- **Phase 2 — Production scale** ⏳ — durable orchestration (Hatchet), vector-DB RAG,
  REST + MCP servers, managed memory (Mem0), tracing (LangFuse), policy (Cedar).

Optional backends already have seams: an `aider` Developer backend and a Docker
sandbox activate automatically when `aider-chat` / Docker are present, falling back
to the built-in inline writer and local sandbox otherwise.

## License

MIT — see [LICENSE](LICENSE).
