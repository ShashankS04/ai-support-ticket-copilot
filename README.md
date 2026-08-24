# AI Support Ticket Copilot

An AI copilot for customer support. It ingests customer emails, runs each one through a
multi-agent [LangGraph](https://langchain-ai.github.io/langgraph/) pipeline
(**triage → RAG → resolver → supervisor**), **auto-sends** a grounded reply when it's
confident, and **escalates to a human review console** when it isn't.

Demo client throughout is **LearnForge**, a fictional online-course platform (its knowledge
base lives in [`backend/Rag Docs/`](./backend/Rag%20Docs)).

This is a monorepo:

| Path | What | Stack |
|------|------|-------|
| [`backend/`](./backend) | API, agent pipeline, RAG, email ingestion, review API | FastAPI · LangGraph · Postgres+pgvector · Redis/RQ · Docker |
| [`frontend/`](./frontend) | Human-agent review console (queue + thread view + actions) | React · TypeScript · Vite · Tailwind |

---

## See it working

### Real email, end to end
A customer emails in about a duplicate charge; the copilot classifies it, retrieves the refund
policy, and **auto-replies** — then when the customer follows up with *"three more charges I
never made — looks like fraud,"* it re-triages to **High** urgency and **escalates to a human**
instead of answering. All over plain email (Gmail shown):

![Customer email thread answered by the AI, then escalated on the fraud follow-up](docs/images/email-thread.png)

### Review queue
Everything the AI wasn't confident enough to auto-send lands here, sorted by urgency, with
status + urgency badges and an "AI draft ready" marker:

![Review queue with urgency/status badges across tickets](docs/images/queue.png)

### Thread view
Each AI message shows the pipeline's reasoning — triage **category** + **urgency**, RAG
**retrieval** confidence — and a pending draft can be **approved**, **edited & sent**, or
**handled manually** (which pauses the AI until you release it):

![Thread view showing per-message AI reasoning and reviewer actions](docs/images/thread.png)

---

## How it works

```
customer email
      │
      ▼
POST /inbound/email ──► thread matching ──► enqueue (Redis/RQ) ──► 202
                                                 │
                                          worker: process_ticket
                                                 │
        ┌────────────────────────────────────────┴───────────────────────────┐
        │                    LangGraph StateGraph                             │
        │   triage ──► rag ──►[resolver]──► supervisor (decision)             │
        └────────────────────────────────────────┬───────────────────────────┘
                                                  │
                 confident + high resolver conf.  │  else / escalation_required
                   & not escalation-required      │
                          ▼                       ▼
                     auto-send reply         human review queue  ──►  frontend console
                     (ticket resolved)       (ai_draft parked)        approve / edit / handle
```

- **Triage** classifies category + urgency using a schema and prompt **generated from a
  per-client taxonomy YAML** — adding a category is a config edit, never an agent-code change.
- **RAG** does hybrid retrieval (pgvector dense cosine + Postgres full-text, fused with
  Reciprocal Rank Fusion) over the KB, then a **relevance gate** decides whether there's
  enough grounding to answer at all.
- **Resolver** drafts a reply grounded *only* in the retrieved chunks (customer text is
  sanitized and never concatenated into the prompt — prompt-injection defense).
- **Supervisor** auto-sends only when RAG is confident **and** resolver confidence clears the
  threshold **and** the urgency isn't a hard escalation flag; otherwise it routes to review
  with a reason.

Every hop writes an `agent_traces` row (inputs/outputs, confidence, latency, tokens), which is
what the thread view reassembles into the per-message reasoning shown above.

See [`backend/README.md`](./backend/README.md) for the full architecture and
[`backend/PRD_AI_Support_Ticket_Copilot.md`](./backend/PRD_AI_Support_Ticket_Copilot.md) for
the spec.

---

## Quick start

**1. Backend** (Postgres+pgvector, Redis, API, worker — all via Docker Compose):

```bash
cd backend
cp .env.example .env          # add your API key(s)
docker compose up --build     # runs migrations, seeds taxonomy, serves API on :8000
curl localhost:8000/ready     # DB reachable + taxonomy seeded
```

**2. Frontend** (review console):

```bash
cd frontend
npm install
npm run dev                   # Vite dev server on http://localhost:5173
```

The dev server proxies `/api/*` to `http://localhost:8000`, so there's no CORS to configure —
just have the backend up. Then open <http://localhost:5173>.

---

## Build status

Phases are built in dependency order; each ends in something runnable.

| Phase | Scope | Status |
|-------|-------|--------|
| 0 | Foundation: Docker Compose, DB models & migrations, LLM abstraction, taxonomy loader | ✅ |
| 1 | Triage agent — taxonomy-driven schema + prompt, structured output, traces | ✅ |
| 2 | RAG agent — KB ingestion into pgvector, hybrid retrieval, relevance gate | ✅ |
| 3 | Resolver + supervisor — grounded drafting, routing decision, ticket state machine | ✅ |
| 4 | Email ingestion & threading — inbound webhook, RQ queue + worker, outbound send, multi-turn | ✅ |
| 5 | Human review dashboard — queue + thread view + approve/edit/handle, edit-diff logging | ✅ |
| 6 | Eval harness — labeled set, LLM-as-judge, baseline vs multi-agent delta | ⬜ |
| 7 | MCP server, observability timeline, deploy | ⬜ |
