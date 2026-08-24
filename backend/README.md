# AI Support Ticket Copilot

Multi-agent support-ticket triage, knowledge retrieval, and response drafting with a
human-in-the-loop review path. Ingests customer emails, routes them through a LangGraph
agent pipeline (triage → RAG → resolver → supervisor), auto-sends when confident, and
escalates to a reviewer dashboard when it isn't. See
[`PRD_AI_Support_Ticket_Copilot.md`](./PRD_AI_Support_Ticket_Copilot.md) for the full spec.

Demo client: **LearnForge**, a fictional online course platform (KB docs in `Rag Docs/`).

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

## Human review (dashboard API)

Tickets the supervisor parks in `pending_agent_review` are worked through a JSON review API
(`app/api/review.py` → `app/services/review.py`):

```
GET  /tickets?status=needs_review&sort=urgency   # the review queue
GET  /tickets/{id}                               # full thread + per-message agent metadata
POST /tickets/{id}/approve                       # send the draft verbatim  → resolved
POST /tickets/{id}/edit    {"reply": "..."}      # send edited text         → resolved
POST /tickets/{id}/reply   {"reply","resolve"}   # free-form reply, no draft needed
POST /tickets/{id}/resolve                       # close without sending
POST /tickets/{id}/handle                        # full escalation          → human_handling
POST /tickets/{id}/release                        # hand back to the AI
```

- **Queue**: ticket summaries filtered by status (`needs_review` aliases
  `pending_agent_review`), sorted by urgency (SLA-hours rank from the active taxonomy, oldest
  first within a band) or age.
- **Thread view**: every message in order, and for each AI message the triage classification,
  RAG sources + relevance score, resolver confidence, and supervisor routing — assembled from
  the `agent_traces` of that turn.
- **Approve** flips the `ai_draft` to `ai_sent`; **edit & send** preserves the original draft
  and stores the sent text as a `human_edited` message. Both dispatch through the same outbound
  `EmailSender` and thread against the latest customer message.
- **Handle manually** sets `human_handling`; the pipeline then *skips drafting* on that ticket
  (a customer reply is still stored) until **release** hands it back.
- **Reply** lets a reviewer send a free-form message with no AI draft to act on — a ticket the
  RAG gate couldn't ground (`no_grounding`) or one they've taken over. It's stored as a
  `human_edited` message and, unlike edit-of-a-draft, is *not* logged in `human_edits` (there's
  no draft to diff against, so it would distort the edit rate). **Resolve** closes a ticket
  without sending.
- **Edit-diff eval signal**: every approve/edit writes a `human_edits` row (AI draft vs. sent
  text + a difflib similarity in `[0,1]`; `edited=false` for a verbatim approval) — the
  real-world "how often does a human change what the AI wrote" signal the eval harness reads.

## Evaluation harness

Quantifies pipeline quality against a **labeled golden set** and proves the improvement over a
naive baseline — so quality claims are measured, not anecdotal. Code in `app/eval/`, data in
`eval/golden_set.yaml`, CLI `copilot-eval`.

**Golden set** — 27 labeled tickets (`eval/golden_set.yaml`), versioned by `taxonomy_version`
so a score change from a taxonomy edit is distinguishable from a real regression. Covers all
categories × urgency bands plus the hard cases: escalation-required (fraud / dispute / account
security / legal), off-topic / no-grounding, and multi-turn follow-ups.

**Two variants, one before/after delta:**
- `multi_agent` — the real pipeline, invoked graph-directly (no ticket rows written).
- `baseline` — the naive "before": a single LLM prompt (raw `app/llm` SDK client) that must
  classify, decide send-vs-escalate, and draft in one shot, given the whole KB in-context — no
  retrieval gate, no structured-output retry, no supervisor policy. A fair baseline, so the
  delta isolates the value of orchestration rather than just "we added a knowledge base".

**Metrics** (each 0–1; PRD §7 targets gated in CI):

| Metric | What it measures | How |
|---|---|---|
| `classification` | category **and** urgency both correct (≥ 0.85 target) | exact match |
| `category` / `urgency` | each field on its own | exact match |
| `escalation` | routed to a human exactly when it should be | exact match on auto-send vs `expect_escalate` |
| `rag_top1` | expected source doc is the **top-1** retrieved chunk (≥ 0.80 target) | exact match over retrieval |
| `resolution_quality` | draft correctness / completeness / tone (≥ 0.80 ≈ 4/5 target) | **DeepEval GEval** rubric, LLM-as-judge |
| `faithfulness` | draft grounded in retrieved context (no hallucination) | **RAGAS**, LLM-as-judge |
| `context_precision` / `context_recall` | retrieval quality vs the reference answer | **RAGAS**, LLM-as-judge |
| `edit_rate` / `mean_similarity` | live signal: how often reviewers change AI drafts | SQL over `human_edits` |

Deterministic metrics (classification, escalation, `rag_top1`) need no judge. The judge is our
own model abstraction (`EVAL_JUDGE_PROVIDER` / `EVAL_JUDGE_MODEL`, defaulting to the pipeline
model) — no vendor lock. Judging with the same model that drafts is subject to self-preference
bias; the rubric adds explicit position/verbosity-bias mitigation, and pointing the judge at a
stronger, different model is a one-line env change.

Results persist to the `eval_runs` table (tagged with variant + taxonomy version) and are read
back as a trend, so scores are tracked over iterations.

```bash
copilot-eval run --variant both --persist   # score the golden set → console + eval/reports/<ts>.md
copilot-eval run --no-ragas                  # GEval only (fast); RAGAS fans out into many judge calls
copilot-eval run --no-judge                  # deterministic metrics only (fastest)
copilot-eval trend                           # per-run scores over time from eval_runs
copilot-eval human-edit-signal               # live human-edit rate from the review log
pytest -m eval                               # the same checks as CI quality gates (deselected by default)
```

> Note: RAGAS decomposes each answer into several judge calls, so a full RAGAS run rate-limits
> on modest LLM keys. `--no-ragas` keeps the (single-call) GEval metric for fast iteration; run
> full RAGAS on a slice or a higher-quota key.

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
  api/               # FastAPI routers (tickets, inbound webhook, review dashboard)
  services/          # pipeline runner, thread matching, outbound send, human review
  eval/              # eval harness: golden-set loader, runners, scorers, judge, report, CLI
alembic/             # migrations (initial schema + pgvector; kb_chunks; human_edits)
config/taxonomy/     # per-client taxonomy YAML (learnforge.yaml)
Rag Docs/            # LearnForge knowledge base (RAG ingestion source)
eval/                # golden_set.yaml (labeled test set) + generated reports/
tests/
```
