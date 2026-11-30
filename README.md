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
export OPENAI_API_KEY=...      # and ADLC_MODEL=<a model on your account>; default gpt-4.1
python -m adlc run --llm openai --name "Claims Portal" --intent "..."
# (Anthropic also supported: --llm anthropic with ANTHROPIC_API_KEY)

# push to a tracker (dry-run prints the exact API requests into workitems.json)
python -m adlc run --tracker jira --name ... --intent ...          # dry-run
python -m adlc run --tracker jira --live --name ... --intent ...   # real calls

# traceability / impact analysis
python -m adlc trace out/claims-portal
python -m adlc trace out/claims-portal --node REQ-2

pip install pytest && pytest -q
```

### Azure DevOps (recommended path)

```bash
cp .env.example .env            # fill ADLC_ADO_ORG, ADLC_ADO_PROJECT, ADLC_ADO_PAT, ADLC_ADO_PROCESS
python -m adlc ado-check        # read-only check of org / project / PAT
python -m adlc run --tracker ado --name "Claims Portal" --intent "..."        # dry-run: see requests
python -m adlc run --tracker ado --live --name "Claims Portal" --intent "..." # creates Epic > Stories > Tasks
```

Stories get the `Microsoft.VSTS.Common.AcceptanceCriteria` field (Agile / Scrum / CMMI) or have it folded into the description (Basic). Each story is tagged with its requirement id (`REQ-n`). Tasks link to their story, and stories link to the epic. If ADO rejects Epic → Story links in your backlog configuration, set `ADLC_ADO_EPIC_TYPE=Feature`. Use a sandbox project for the first live run.

Tracker credentials (env vars): ADO `ADLC_ADO_ORG, ADLC_ADO_PROJECT, ADLC_ADO_PAT` · Jira `JIRA_BASE_URL, JIRA_EMAIL, JIRA_TOKEN, JIRA_PROJECT` · Asana `ASANA_TOKEN, ASANA_PROJECT_GID` · GitHub `GITHUB_TOKEN, GITHUB_REPO`.

## Map of the code to the concepts

| Concept | Where | Production swap |
|---|---|---|
| AI-DLC phases and approval gates | `adlc/workflow.py` | Add Operations phase, Jira/ADO status sync |
| Agent personas (BMAD-style) | `adlc/agents.py` | Add Test Architect, UX, Security reviewer |
| Spec-driven artifacts | `out/<name>/specs/*.md` | Adopt Spec Kit / Kiro templates per client |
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
