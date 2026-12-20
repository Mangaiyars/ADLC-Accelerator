# ADLC Reference Accelerator

A runnable, cloud-neutral reference for an AI-DLC style flow: **intent → requirements → stories → design (RAG-grounded) → work items in your tracker → generated project + tests → traceability**, with human approval gates and an audit log. Python 3.10+, no runtime dependencies.

## Quick start

```bash
# offline demo (mock LLM, local work-item file)
python -m adlc run --name "Claims Portal" \
  --intent "A claims portal where customers can register, track claims and upload documents" \
  --auto-approve

# interactive: approve / revise-with-feedback / quit at every stage
python -m adlc run --name "Claims Portal" --intent "..."

# real model: OpenAI
export OPENAI_API_KEY=...      # and ADLC_MODEL=<a model on your account>; default gpt-4.1 if unset or blank
python -m adlc run --llm openai --name "Claims Portal" --intent "..."
# (Anthropic also supported: --llm anthropic with ANTHROPIC_API_KEY)

# push to a tracker (dry-run prints the exact API requests into workitems.json)
python -m adlc run --tracker jira --name ... --intent ...          # dry-run
python -m adlc run --tracker jira --live --name ... --intent ...   # real calls

# traceability / impact analysis
python -m adlc trace out/claims-portal/REPLACE_WITH_RUN_ID
python -m adlc trace out/claims-portal/REPLACE_WITH_RUN_ID --node REQ-2

pip install pytest && pytest -q
```

## React / Next.js interface

The UI uses the existing Python `Workflow`, LLMs, trackers, knowledge base, and traceability graph. The local Python bridge runs the workflow in a background thread and waits at the same approval gates as the CLI. Runs do not pause or resume after the bridge process stops; keep that process running for the duration of a run. Provider and tracker credentials are read only by Python from its environment or the repository `.env` file.

Requirements: Python 3.10+ and Node.js 22.12+ (npm 10+). Install the UI dependencies once:

```bash
npm install
```

Copy `.env.example` to `.env` and fill only the credentials for the provider / tracker you intend to use. Start the bridge and UI in separate terminals, from the repository root:

```bash
# Terminal 1: Python API bridge and existing agent workflow
python -m adlc.server

# Terminal 2: React interface
npm run dev
```

Open <http://localhost:3000>. The Python bridge listens on `127.0.0.1:8765`; configure `ADLC_API_HOST`, `ADLC_API_PORT`, and `ADLC_OUT` to change its bind address, port, or artifact output directory. Each run is isolated under `out/<name>/<run-id>` so repeated and concurrent runs do not overwrite one another. Set `ADLC_API_URL` for Next.js when the bridge uses a different address. `ADLC_UI_ORIGIN` changes the bridge's allowed UI origin. The bridge only answers requests whose `Host` header is `localhost`, `127.0.0.1`, `::1` or `ADLC_API_HOST`; add others with `ADLC_ALLOWED_HOSTS` (comma-separated). The server reads `.env` using the existing minimal loader; shell environment values take precedence.

### Claims Portal demo

Open <http://localhost:3000/claims> to use the local claims demo (use the port printed by Next.js if 3000 is occupied). It supports claim submission with receipt and policy validation, employee status tracking, manager and department review, senior approval, payout status, and an audit/notification timeline. Claims and receipt files persist in the current browser profile using IndexedDB.

This is a single-browser demo: role switching simulates roles and is not authentication or server-side role-based access control. It does not encrypt receipt data, send email, or implement six-month archival. Do not enter real employee or financial data. Production use requires authenticated identities, server-side authorization, encrypted storage and transport, notification delivery, and a retention service.

The LLM choices are `mock`, `openai`, and `anthropic`. The tracker choices are `local`, `ado` (Azure DevOps), `jira`, `asana`, and `github` (GitHub Issues). Non-local tracker runs stay in dry-run mode unless **Create items in the live tracker** is selected and the additional live-write confirmation is checked. The UI displays planned work items separately from items sent to a live tracker. Each step shows its agent, and the step in progress is highlighted. If tests still fail after the automatic repairs, **Repair & retest** reruns them and gives the Fixer agent up to two more attempts, with optional guidance; it never changes work items. When a run completes, the page shows a **Try the generated code** link (`http://localhost:3000/try/<run-id>`). That page runs each story's generated module with your input, offers example inputs taken from the generated tests, and keeps the module's in-memory data until you reset it. It is a local test page, not a finished application, and works only while both servers are running. Generated code is executed during verification after you approve construction; review the generated project before approving. Run snapshots and the last run ID are stored locally. If the bridge restarts during an active run, it restores that run as interrupted; it cannot resume the approval wait.

To build the UI and run its focused UI checks:

```bash
npm run build
npm test
```

The Python bridge and workflow integration tests are included in `pytest -q`, which collects only `tests/`. Generated projects under `out/` keep their own tests; run `pytest -q` inside a generated `project/` folder to check one.

### Azure DevOps Agile (recommended process)

Use an **Agile** Azure DevOps project for this workflow. Its native hierarchy maps directly to the generated work: **Epic → User Story → Task**. Agile User Stories also have a dedicated Acceptance Criteria field, so generated Given/When/Then criteria remain structured in ADO. Scrum can be auto-detected and maps to Epic → Product Backlog Item → Task; Basic and CMMI use different story types and are less direct fits for the agent's story output. The adapter checks the project's actual work item types before live writes and stops if they do not match the configured process.

```bash
cp .env.example .env            # fill ADLC_ADO_ORG and ADLC_ADO_PAT; ADLC_ADO_PROJECT is optional; keep ADLC_ADO_PROCESS=agile
python -m adlc ado-check        # read-only check of org / project / PAT
python -m adlc run --tracker ado --name "Claims Portal" --intent "..."        # dry-run: see requests
python -m adlc run --tracker ado --live --name "Claims Portal" --intent "..." # creates Epic > Stories > Tasks
```

In live mode, a project that does not exist is created as a private project after you approve the Work items stage. Its name is `ADLC_ADO_PROJECT`, or the run's project name if that is blank, and its process is `ADLC_ADO_PROCESS` (default Agile). This needs a PAT with **Project and Team: Read, write, & manage** as well as **Work Items: Read & write**, and an account allowed to create projects. An existing project is reused. If a later step fails, created work items are rolled back but the new project is kept.

Stories get the `Microsoft.VSTS.Common.AcceptanceCriteria` field (Agile / Scrum / CMMI) or have it folded into the description (Basic). Each story is tagged with its requirement id (`REQ-n`). Tasks link to their story, and stories link to the epic. If ADO rejects Epic → Story links in your backlog configuration, set `ADLC_ADO_EPIC_TYPE=Feature`. Use a sandbox project for the first live run.

Tracker credentials (env vars): ADO `ADLC_ADO_ORG, ADLC_ADO_PROJECT, ADLC_ADO_PAT` · Jira `JIRA_BASE_URL, JIRA_EMAIL, JIRA_TOKEN, JIRA_PROJECT` · Asana `ASANA_TOKEN, ASANA_PROJECT_GID` · GitHub `GITHUB_TOKEN, GITHUB_REPO`.

## Map of the code to the concepts

| Concept | Where | Production swap |
|---|---|---|
| AI-DLC phases and approval gates | `adlc/workflow.py` | Add Operations phase, Jira/ADO status sync |
| Agent personas (BMAD-style) | `adlc/agents.py` | Add Test Architect, UX, Security reviewer |
| Spec-driven artifacts | `out/<name>/<run-id>/specs/*.md` | Adopt Spec Kit / Kiro templates per client |
| RAG | `adlc/rag.py` (BM25) | pgvector, OpenSearch, Azure AI Search, Vertex Search |
| Knowledge graph | `adlc/graph.py` (JSON) | Neo4j, Neptune, Cosmos Gremlin; add code-graph ingestion |
| Project generation | `adlc/scaffold.py` | Per-client golden-path templates |
| Work-item agents | `adlc/trackers.py` | Add Linear, ServiceNow, ClickUp, monday.com |
| Cloud/model binding | `adlc/llm.py` | Add Bedrock, Azure AI Foundry, Vertex AI classes |
| Governance | `audit.jsonl`, gates | Signed audit store, eval gates in CI |

## Honest limits

- The `mock` LLM generates placeholder code so the pipeline is demonstrable offline. Real quality needs `--llm anthropic` (or another provider).
- Tracker adapters are covered by request-shape tests, not live integration tests; try `--live` against a sandbox project first.
- Retrieval is keyword BM25, and the graph is a simple traceability model. Both are deliberately small seams for the upgrades above.
