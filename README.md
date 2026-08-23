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
| **2** | RAG agent — KB ingestion into pgvector, hybrid (dense + full-text) retrieval, relevance gate | ✅ done |
| **3** | Resolver + supervisor orchestration — grounded drafting, routing decision, ticket state machine | ✅ done |
| **4** | Email ingestion & threading — inbound webhook, RQ async queue + worker, outbound send, multi-turn, Postgres checkpointer | ✅ done |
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
kb-ingest                     # chunk + embed the KB into pgvector (needs GOOGLE_API_KEY)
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

## Knowledge base (RAG)

The RAG agent retrieves grounding context from the LearnForge KB before any response is
drafted, and gates on relevance so an ungrounded ticket is never answered from thin air.

- **Chunking**: heading-section, structure-first — one chunk per markdown section, titled
  with its `H1 › H2` breadcrumb. No cross-section overlap (only a safety-net overlap when
  an oversized section must be split).
- **Retrieval**: hybrid, entirely in Postgres — pgvector cosine (dense) + full-text
  `ts_rank_cd` (lexical), fused with Reciprocal Rank Fusion.
- **Relevance gate**: keyed off the best chunk's dense cosine similarity → `confident` /
  `low_confidence` / `no_good_match` (thresholds in `.env`, tuned in Phase 6).
- **Index scope**: the policy/FAQ `.md` docs only. `resolved_tickets_sample.json` is left
  out of the index (it's reserved as eval queries + resolver few-shot examples) so an eval
  query can't retrieve itself.

```bash
kb-ingest [path]   # chunk + embed the KB into pgvector (default: KB_DOCS_PATH); idempotent
kb-ingest --force  # truncate and reindex
kb-ingest --stats  # chunk counts by source doc
```

## Pipeline & routing

`POST /tickets` runs the ticket through a LangGraph `StateGraph`:
`triage → rag → [resolver] → decision`. The resolver only runs when the RAG gate is
`confident` (a conditional edge skips it otherwise, so no drafting call is spent on
ungrounded context). The supervisor then decides **auto-send vs human review**:

```
auto_send  ⟺  rag == confident  AND  resolver_confidence ≥ RESOLVER_CONFIDENCE_THRESHOLD
                                AND  urgency is not escalation_required
```

Auto-send stores the reply as an `ai_sent` message, dispatches it via the outbound
`EmailSender`, and marks the ticket `resolved`; otherwise the draft is stored as `ai_draft`
and the ticket is parked in `pending_agent_review` with a routing reason
(`no_grounding` / `escalation_required` / `low_confidence`). Every hop writes an
`agent_traces` row (input/output, confidence, latency, tokens).

## Email ingestion (async)

Real customer email arrives at the **inbound webhook** and is processed off the request
path:

```
POST /inbound/email ──► match thread (alias, else In-Reply-To/References, else new ticket)
                    ──► store customer message ──► enqueue RQ job ──► 202 (returns fast)
                                                          │
                                worker container ─────────┘──► process_ticket (full pipeline)
```

- **Thread matching**: primary is the `ticket+<id>@<domain>` reply-to alias; fallback is
  `In-Reply-To`/`References` matched against stored outbound `Message-ID`s. No match opens a
  new ticket. A reply to a `resolved` ticket flips it to `reopened`.
- **Async**: the webhook enqueues to Redis (RQ) and a separate `worker` service runs the
  pipeline, so a burst of mail can't block the API. A per-sender rate limit guards the webhook.
- **Multi-turn**: each reply re-runs the pipeline with prior thread messages passed as context.
- **Checkpointer**: LangGraph state is Postgres-backed (`CHECKPOINTER=postgres`), shared
  between the API and the worker process.
- `POST /tickets` remains a synchronous convenience path (same `process_ticket` service),
  used for testing, evals, and the MCP server.

## Project layout

```
app/
  config.py          # pydantic-settings, single source of runtime config
  logging.py         # structlog setup
  main.py            # FastAPI app (health/ready; agent endpoints from Phase 1)
  db/                # SQLAlchemy engine, session, ORM models (PRD 5.7)
  llm/               # swappable LLM provider abstraction (chat + embeddings)
  rag/               # KB chunking, ingestion (kb-ingest), hybrid retrieval
  taxonomy/          # taxonomy config schema + versioned YAML->DB loader
alembic/             # migrations (initial schema + pgvector extension; kb_chunks)
config/taxonomy/     # per-client taxonomy YAML (learnforge.yaml)
Rag Docs/            # LearnForge knowledge base (RAG ingestion source)
tests/
```
