# ADLC Accelerator: Quick Manual

Turns a plain-language statement of intent into specs, work items, generated code, tests and a traceability report. A human approves each stage.

## What it does

| Stage | Agent | Output |
|---|---|---|
| Requirements | Analyst | `specs/requirements.md` |
| User stories | Product manager | `specs/stories.md` (Given/When/Then criteria) |
| Design | Architect | `specs/design.md`, grounded in your standards (`knowledge/`) via keyword search |
| Work items | Scrum master | Epic > Stories > Tasks pushed to a tracker |
| Construction | Developer + QA | `project/` with one Python module and one pytest file per story |
| Verification | Fixer | Runs the tests and auto-repairs failures (up to 2 rounds) |
| Governance | n/a | `audit.jsonl` (every agent call and approval), `graph.json`, `TRACEABILITY.md` |

## Choices

- **Model:** `mock` (offline demo), `openai`, `anthropic`
- **Tracker:** `local` (file), `ado` (Azure DevOps), `jira`, `asana`, `github` (Issues). Non-local trackers are **dry-run** unless `--live` is set.
- **Approval:** at each stage you can approve, revise with feedback (max 2 revisions) or quit. `--auto-approve` skips the gates.

## Use it

```bash
# Run (outputs go to out/<name>/)
python -m adlc run --name "Claims Portal" --intent "..." [--llm openai] [--tracker ado] [--live] [--auto-approve]

# Traceability / impact analysis
python -m adlc trace out/claims-portal [--node REQ-1]

# Check Azure DevOps credentials (read-only)
python -m adlc ado-check

# Web UI: run both, then open http://localhost:3000
python -m adlc.server
npm install; npm run dev
```

## Setup

1. Python 3.10+ and `pip install pytest`. Node 22+ is needed only for the UI.
2. Copy `.env.example` to `.env` and fill in only the keys you need: model key, tracker credentials. Never commit `.env`.

## Limits

- The `mock` model writes placeholder code. Real quality needs a real model.
- Tracker adapters are tested by request shape only. Try `--live` on a sandbox project first.
- Web UI runs live in memory only. They are lost if the server restarts.
