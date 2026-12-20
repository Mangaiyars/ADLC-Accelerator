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
| Verification | Fixer | Runs the tests and auto-repairs failures (up to 2 rounds); in the UI, **Repair & retest** starts another 2 rounds |
| Governance | n/a | `audit.jsonl` (every agent call and approval), `graph.json`, `TRACEABILITY.md` |

## Choices

- **Model:** `mock` (offline demo), `openai`, `anthropic`
- **Tracker:** `local` (file), `ado` (Azure DevOps), `jira`, `asana`, `github` (Issues). Non-local trackers are **dry-run** unless `--live` is set.
- **Approval:** at each stage you can approve, revise with feedback (max 2 revisions) or quit. `--auto-approve` skips the gates.

## Use it

```bash
# Run (outputs go to out/<name>/<run-id>/)
python -m adlc run --name "Claims Portal" --intent "..." [--llm openai] [--tracker ado] [--live] [--auto-approve]

# Traceability / impact analysis
python -m adlc trace out/claims-portal/REPLACE_WITH_RUN_ID [--node REQ-1]

# Check Azure DevOps credentials (read-only)
python -m adlc ado-check

# Web UI: run both, then open http://localhost:3000
python -m adlc.server
npm install; npm run dev
```

## Try the result

When a web UI run completes, open its **Try the generated code** link (`http://localhost:3000/try/<run-id>`) to run each story with your own input and check it against the acceptance criteria.

## Setup

1. Python 3.10+ and `pip install pytest`. Node 22+ is needed only for the UI.
2. Copy `.env.example` to `.env` and fill in only the keys you need: model key, tracker credentials. Never commit `.env`.

## Limits

- The `mock` model writes placeholder code. Real quality needs a real model.
- Tracker adapters are tested by request shape only. Try `--live` on a sandbox project first.
- The bridge stores run snapshots locally and the UI restores an active or completed run after a page refresh (failed and stopped runs are not restored). **Clear** removes a finished run from the page; its files stay on disk. If the bridge restarts during an active run, it marks that run interrupted; approval waits cannot resume.
- Generated Python code and tests run with the current user's permissions after construction is approved; inspect the generated files before approving verification.

## Azure DevOps process

A live run creates the project if it does not exist, after the Work items approval. The PAT then also needs Project and Team: Read, write, & manage.

Use the Agile process template: the adapter creates an Epic, User Stories with acceptance criteria in the dedicated field, and Tasks linked under each story. Live writes are preflighted against the configured project's actual work item types.
