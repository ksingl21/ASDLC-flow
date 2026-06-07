# agentic-sdlc

Multi-agent SDLC pipeline. Six agents — PM, Architect, UI/UX Designer, Developer, Tester, Judge — collaborate to turn a feature request into a PRD, design, code, and tests, gated by an impartial Judge after every step.

This is **Phase 1a — the walking skeleton.** It runs end-to-end and produces artifacts but skips: HITL gates, git/Docker sandboxing, Aider, two-pass Judge, REST/MCP. Those land in Phase 1b/2.

## Install (dev)

```bash
cd "/Users/kapilsingla/Documents/application worker agents"

# Recommended: uv (https://github.com/astral-sh/uv)
uv venv
uv pip install -e .

# Or with plain pip
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Environment

Set whatever provider keys you need. LiteLLM reads them automatically:

```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
export GEMINI_API_KEY=...
```

## Set up a project

```bash
cd ~/code/your-project
agents init                              # creates .agents/
$EDITOR .agents/config.yaml              # fill in `model:` for each agent
agents doctor                            # sanity-check
```

Model names use LiteLLM format, e.g.:

```yaml
agents:
  pm:        { model: "anthropic/claude-sonnet-4-5" }
  architect: { model: "anthropic/claude-opus-4-7" }
  developer: { model: "anthropic/claude-sonnet-4-5" }
  tester:    { model: "anthropic/claude-haiku-4-5" }
  judge:     { model: "anthropic/claude-opus-4-7" }
```

## Run

```bash
agents run "add Google OAuth login"
agents list-runs
agents artifacts <run_id>
```

## Test

The automated suite uses mocked LLM responses, so it does not require API keys
or consume provider credits.

```bash
PYTHONPATH=src:. .venv/bin/python -m unittest discover -v
```

## Artifacts

Each run lands in `.agents/runs/<run_id>/artifacts/`:

| File | Producer |
|---|---|
| `prd.md` | PM |
| `architecture.md` | Architect |
| `design_spec.md` | UI/UX Designer *(only if Architect declared frontend = YES)* |
| `implementation.md` | Developer |
| `test_plan.md` | Tester |
| `judge_step_1_pm.md` … `judge_step_5_tester.md` | Judge per step |
| `judge_e2e.md` | Final Judge |

A symlink at `.agents/artifacts/` always points to the most recent run.

## Phase 1a limitations

- Whole-file outputs only (Phase 1b will use Aider's search/replace blocks).
- No filesystem writes outside `.agents/runs/<run_id>/` — the Developer's code is rendered as fenced code blocks inside `implementation.md`, not written to disk.
- No git branch isolation, no Docker sandbox, no HITL pauses.
- Judge is single-pass; Phase 1b adds the two-pass checklist gate.
- No streaming output. Each step blocks on the LLM call.

## Layout

```
src/agentic_sdlc/
├── cli.py             # typer commands
├── config.py          # YAML -> typed Config
├── envelope.py        # MessageEnvelope
├── llm_client.py      # LiteLLM wrapper
├── orchestrator.py    # sequential loop + per-step Judge + E2E Judge
└── agents/
    ├── base.py
    ├── pm.py
    ├── architect.py
    ├── uiux_designer.py
    ├── developer.py
    ├── tester.py
    └── judge.py
```
