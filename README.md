# AI Support Ticket Copilot

Multi-agent support-ticket triage, knowledge retrieval, and response drafting with a
human-in-the-loop review path. Ingests customer emails, routes them through a LangGraph
agent pipeline (triage → RAG → resolver → supervisor), auto-sends when confident, and
escalates to a reviewer dashboard when it isn't. See
[`PRD_AI_Support_Ticket_Copilot.md`](./PRD_AI_Support_Ticket_Copilot.md) for the full spec.

Demo client: **LearnForge**, a fictional online course platform (KB docs in `Rag Docs/`).

## Build phases

The project is built in dependency order — each phase ends in something runnable.

| Phase | Scope | Status |
|-------|-------|--------|
| **0** | Foundation: Docker Compose (Postgres+pgvector, Redis, FastAPI), DB models & migrations, LLM abstraction, taxonomy loader | ✅ done |
| **1** | Triage agent (LangChain/LangGraph) — dynamic Pydantic schema + prompt from taxonomy, structured output, `POST /tickets`, traces | ✅ done |
| 2 | RAG agent — KB ingestion into pgvector, hybrid BM25+dense retrieval, relevance gate | ⬜ |
| 3 | Resolver + supervisor orchestration (LangGraph persistent state), routing decision | ⬜ |
| 4 | Email ingestion & threading, async queue, outbound send, ticket state machine | ⬜ |
| 5 | Human review dashboard (queue + thread view + approve/edit/handle, edit-diff logging) | ⬜ |
| 6 | Eval harness — labeled set, LLM-as-judge, baseline vs multi-agent delta | ⬜ |
| 7 | MCP server (FastMCP), observability timeline, deploy | ⬜ |

## Tech stack (v1 pragmatic cut)

Postgres (+pgvector) · Redis · FastAPI · LangGraph · Anthropic (swappable) · Docker Compose.

## Quick start

```bash
cp .env.example .env          # add your ANTHROPIC_API_KEY
docker compose up --build     # boots Postgres+Redis, runs migrations, seeds taxonomy, serves API
```

Then:

- Liveness:  `curl localhost:8000/health`
- Readiness: `curl localhost:8000/ready`   (checks DB + that the taxonomy is seeded)

### Local (without Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
# point DATABASE_URL/REDIS_URL at localhost, then:
alembic upgrade head
ticket-taxonomy load          # seed LearnForge taxonomy from config/taxonomy/learnforge.yaml
uvicorn app.main:app --reload
pytest                         # config-parsing smoke tests (no DB/network needed)
```

## Taxonomy is config, not code

Categories and urgency levels live in `config/taxonomy/<client>.yaml` and are loaded into a
versioned `taxonomy` DB table. From Phase 1 the triage agent's output schema and system prompt
are generated from this config, so adding a category never touches agent code.

```bash
ticket-taxonomy load [path]   # load a YAML (default: TAXONOMY_CONFIG_PATH) — activates that version
ticket-taxonomy show          # print the currently active taxonomy
```

## Project layout

```
app/
  config.py          # pydantic-settings, single source of runtime config
  logging.py         # structlog setup
  main.py            # FastAPI app (health/ready; agent endpoints from Phase 1)
  db/                # SQLAlchemy engine, session, ORM models (PRD 5.7)
  llm/               # swappable LLM provider abstraction (Anthropic first)
  taxonomy/          # taxonomy config schema + versioned YAML->DB loader
alembic/             # migrations (initial schema + pgvector extension)
config/taxonomy/     # per-client taxonomy YAML (learnforge.yaml)
Rag Docs/            # LearnForge knowledge base (RAG ingestion source, Phase 2)
tests/
```
