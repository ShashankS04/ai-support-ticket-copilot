# PRD: AI Support Ticket Copilot

**Author:** Shashank Sangalad
**Status:** Draft v1.0
**Type:** Personal portfolio project (production-grade architecture)

---

## 1. Summary

An AI-powered support ticket triage and resolution system that ingests customer emails, classifies and routes them through a multi-agent pipeline (triage → knowledge retrieval → response drafting), and hands off to a human reviewer whenever the system isn't confident enough to auto-respond. The system supports full email threading (a ticket is a conversation, not a single request/response pair), logs every agent decision for evaluation and observability, and exposes itself as an MCP server so the pipeline is tool-callable from other AI clients.

This is not a live chat/voice agent. It is an asynchronous, queue-based copilot for a support team — closer to how production support-AI systems (Zendesk AI, Intercom Fin, Atomicwork) actually operate in 2026, where full autonomy on customer-facing responses is avoided due to liability risk.

---

## 2. Problem statement

Support teams receive a continuous stream of email tickets that require: reading and understanding the issue, classifying category/urgency, searching internal docs or policies for relevant context, and drafting an accurate, on-brand response. Doing this manually is slow and inconsistent; naive single-prompt LLM automation is unreliable and produces bad responses with no visibility into why. There is no cheap way today to know whether an AI-drafted response is trustworthy enough to send without a human checking it first.

---

## 3. Goals

- Automatically triage and draft responses for incoming support email tickets.
- Support real multi-turn ticket threads (a ticket can have several customer replies and AI/human replies over time), not just single-shot requests.
- Route low-confidence responses to a human review queue instead of auto-sending them.
- Provide a human-agent UI showing the full email thread, including every past AI draft, so a reviewer has full context before approving, editing, or taking over.
- Quantitatively evaluate the pipeline's accuracy and improvement over time using a dedicated eval harness, not just anecdotal testing.
- Instrument the pipeline with full observability (per-agent traces, latency, token cost) so behavior is debuggable and demonstrable.
- Package the pipeline as an MCP server so it's usable as a tool from other AI clients (Claude, internal assistants, etc.), reusing the FastMCP pattern from prior work.

### Non-goals

- Live chat or voice conversation handling (that is a separate, different project).
- Multi-channel support (Slack, WhatsApp, in-app chat) — email only for v1.
- Fully autonomous sending with no human safety net — the human-in-the-loop path is a permanent feature, not a temporary training-wheels stage.
- Multi-tenant / multi-org SaaS support — this is a single-workspace system.

---

## 4. Personas

| Persona | Description | Needs |
|---|---|---|
| Customer | Sends a support ticket via email, may reply multiple times | Fast, accurate, human-quality responses |
| Support agent (human reviewer) | Reviews AI-flagged tickets in a queue | Full thread context, AI's reasoning and sources, fast approve/edit/reject actions |
| Engineer (you) | Builds and maintains the system | Observability into agent decisions, an eval harness to measure and improve quality over time |

---

## 5. System architecture

### 5.1 High-level flow

1. Customer sends an email to a support address, or replies to an existing ticket thread.
2. An inbound email webhook receives the raw email and parses it into structured data.
3. The system matches the email to an existing ticket (by a unique reply-to alias or thread headers) or creates a new ticket.
4. The new message is stored, and the agent pipeline is triggered with the full thread history as context.
5. A supervisor agent orchestrates specialist agents: triage → knowledge retrieval → response drafting.
6. Based on confidence thresholds at each stage, the supervisor either auto-sends the response or routes the ticket to the human review queue.
7. A human reviewer sees the full thread (customer messages, AI drafts, past human edits) in a dashboard and approves, edits, or takes over.
8. Every step is logged for evaluation and observability.

### 5.2 Agent pipeline (multi-agent architecture)

- **Supervisor agent** — orchestrator. Receives the ticket/thread, decides routing, and makes the final auto-send-vs-escalate decision based on downstream confidence scores. Implemented as a LangGraph graph with persistent, resumable state keyed by `ticket_id` (LangGraph's native `thread_id` concept maps directly to this).
- **Triage agent** — classifies category and urgency using structured output validated against a Pydantic schema. The category and urgency taxonomy is configurable (see Section 5.4a), not hardcoded, since different companies use different ticketing taxonomies. Malformed output triggers one retry, then falls back to `unclassified — needs human`.
- **RAG agent** — retrieves relevant knowledge base content (ChromaDB vector store, hybrid BM25 + dense retrieval, consistent with prior RAG chatbot work). Owns its own relevance/similarity threshold check and reports `confident` or `low_confidence / no_good_match` back to the supervisor — this gate exists before any drafting work is done, to avoid wasting an LLM call on ungrounded context.
- **Resolver agent** — only runs if RAG returned confident context. Drafts a response using the triage classification and retrieved context, and self-reports a confidence score on its own draft.
- **Supervisor (final decision)** — combines RAG confidence and resolver confidence against configurable thresholds to decide: auto-send, or flag for human review.

### 5.3 Configurable ticket taxonomy

Different companies use different category and urgency taxonomies in their ticketing systems (a SaaS billing inbox looks nothing like an internal IT helpdesk). The taxonomy is therefore treated as **configuration, not code**:

- **Taxonomy definition**: categories and urgency levels are defined in a versioned config (YAML/JSON at first, migrated to a database table once an admin UI exists), each with an `id`, a human-readable `label`, and a `description` used to give the LLM real semantic grounding rather than a bare label to guess at. Urgency levels can carry metadata such as `sla_hours` and `escalation_required`.

  ```yaml
  categories:
    - id: billing
      label: "Billing & payments"
      description: "Charges, refunds, invoices, subscription changes"
    - id: bug
      label: "Bug report"
      description: "Something is broken or not working as expected"
    - id: access
      label: "Account access"
      description: "Login issues, password resets, permissions"
    - id: feature_request
      label: "Feature request"
      description: "Customer asking for new functionality"

  urgency_levels:
    - id: low
      sla_hours: 48
    - id: medium
      sla_hours: 12
    - id: high
      sla_hours: 2
      escalation_required: true
  ```

- **Dynamic schema generation**: the triage agent's Pydantic output model is built programmatically from this config at startup (e.g. via `create_model()` with a `Literal` type constructed from the configured category/urgency IDs), instead of a hand-written enum. Adding or renaming a category does not require touching the agent's code.
- **Dynamic prompt injection**: the triage agent's system prompt is generated from the same config, including each category's description, so classification reasoning is grounded in the actual definitions rather than assumed from the label text alone.
- **Ticket-system mapping layer**: a small mapping table translates internal category/urgency IDs to whatever field names and values the target ticketing system expects (Zendesk, Jira Service Management, Freshdesk, or an internal tool), so the agent pipeline's internal taxonomy stays stable even if the ticketing backend changes.
- **Admin-editable**: taxonomy lives in the database (a `taxonomy` table, versioned) with a simple edit interface, so changing categories is a config change, not a redeploy.
- **Eval set versioning**: every eval run and test case is tagged with the taxonomy version it was scored against, so a change in measured accuracy can be distinguished from a change in the underlying category definitions.

### 5.4 Threaded conversation state

- Tickets are conversations, not one-shot requests. State model: `open → pending_agent_review → resolved → reopened` (a customer reply to a resolved ticket flips it back to open).
- Each ticket's full message history is stored and passed into the graph on every new turn — triage may not need to rerun on every follow-up, but RAG and resolution generally should, since follow-ups can introduce new questions or context.
- LangGraph's persistent state per `thread_id` is used natively so the system isn't fighting the framework to support multi-turn threads.

### 5.5 Email ingestion and webhooks

- Inbound email webhook (Mailgun / Postmark / SendGrid Inbound Parse) receives raw emails as structured JSON (from, subject, body, message-id, in-reply-to headers) via a FastAPI endpoint.
- Thread matching uses a unique reply-to alias per ticket (`ticket+<ticket_id>@yourdomain.com`) as the primary matching strategy, since subject-line matching is unreliable (`Re: Re: Fwd:` chains). `In-Reply-To` / `References` headers are used as a fallback matcher.
- New tickets (no matching alias) create a new ticket row and generate a new reply-to alias.
- Every inbound email is stored as a `messages` row tagged `sender_type: customer`, then triggers the agent pipeline asynchronously (queued job, not a blocking webhook response).
- Outbound sending (auto-sent or human-approved) goes through a transactional email API using the same reply-to alias, so the customer's future replies keep threading correctly.

### 5.6 Human agent dashboard (UI)

- **Ticket queue view**: list of tickets filtered by status (`needs_review`, `open`, `resolved`), sortable by urgency and age.
- **Thread view**: the full conversation in one scrollable view — customer messages, AI drafts (sent or pending), and human-edited messages, each labeled with sender type, timestamp, and (for AI messages) the triage classification, RAG source(s) and relevance score, and confidence score.
- **Actions per pending draft**: Approve & send, Edit & send, Handle manually (full escalation, AI stops drafting on this ticket until reviewer releases it back).
- Every human edit is diffed and stored (AI's original draft vs. the human's final text) — this diff becomes eval data for measuring "how often does a human need to change what the AI wrote."

### 5.7 Data model (core tables)

- `tickets`: id, customer_email, reply_to_alias, status, priority, category, created_at, updated_at
- `messages`: id, ticket_id, sender_type (customer / ai_draft / ai_sent / human_edited), body, created_at
- `agent_traces`: id, ticket_id, message_id, agent_name, input, output, confidence_score, latency_ms, token_count, created_at
- `eval_runs`: id, run_timestamp, test_case_id, expected_output, actual_output, score, taxonomy_version, notes
- `taxonomy`: id, version, category_id, label, description, urgency_id, sla_hours, escalation_required, is_active

### 5.8 Guardrails and failure handling

- Structured-output validation (Pydantic) on the triage agent with a single retry before falling back to manual classification.
- RAG confidence gate before any response is drafted, preventing hallucinated answers from ungrounded context.
- Basic prompt-injection defense: sanitize/strip instruction-like text from customer email bodies before they're concatenated into system prompts.
- Rate limiting on inbound webhook processing to prevent abuse or runaway loops.
- All auto-send decisions are reversible in principle — sent messages remain visible and annotated in the thread view for audit purposes.

### 5.9 Evaluation harness

- A labeled test set of 20–30 tickets with expected category, urgency, and expected escalation behavior.
- A scoring script runs the full pipeline against the test set and reports: classification accuracy, RAG retrieval relevance, and resolution quality (LLM-as-judge rubric scoring correctness / tone / completeness on a 1–5 scale).
- Baseline comparison: run once with a naive single-prompt approach and once with the multi-agent pipeline, and report the delta as the core "before/after" proof point.
- Eval scores are tracked over time in the `eval_runs` table as prompts/routing are tuned, to show measurable improvement (e.g., 62% → 84%).
- The human-edit diff log (Section 5.5) is treated as an ongoing, real-world eval signal in addition to the static test set.

### 5.10 Observability

- Per-ticket trace showing the full agent hop sequence with timestamps, stored in `agent_traces`.
- Token usage and latency tracked per agent call, to support cost/performance discussion.
- Minimum viable implementation: Postgres + a small FastAPI endpoint rendering the trace as a timeline. Stretch: LangSmith integration for faster setup.

### 5.11 MCP server exposure

- The pipeline is wrapped as an MCP server (FastMCP, consistent with prior work exposing GitHub/Jira/email as AI-accessible tools), exposing tools such as `triage_ticket`, `search_knowledge_base`, and `draft_response`, so the system is callable from Claude or other MCP-compatible clients, not just its own dashboard.

---

## 6. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Agent orchestration | LangGraph | Persistent per-thread state, native support for multi-turn tickets, conditional routing |
| API layer | FastAPI | Async support for webhook ingestion and agent calls, Pydantic-native |
| Primary database | PostgreSQL | Tickets, messages, traces, evals, taxonomy — relational integrity for ticket state |
| Vector store | ChromaDB (or pgvector on Postgres for less infra) | Hybrid BM25 + dense retrieval for the RAG agent |
| Cache / session state | Redis | Fast in-flight state for active agent runs, rate limiting |
| Message queue | Redis Streams or a lightweight queue (Celery/RQ) | Decouples webhook receipt from pipeline execution — the webhook returns fast, processing happens async |
| Email ingestion | Mailgun / Postmark / SendGrid Inbound Parse | Inbound parse webhooks, reply-to aliasing |
| Email sending | Same provider's transactional send API, with SPF/DKIM/DMARC configured | Deliverability and thread continuity |
| LLM provider | Anthropic API (Claude) or OpenAI, behind a thin abstraction layer | Swappable, supports model-choice benchmarking as part of the eval story |
| Containerization | Docker | Reproducible local dev and deployment |
| Orchestration / deploy | Docker Compose (dev); Kubernetes or a managed platform (Render / Fly.io / ECS) for prod | K8s if targeting that skill explicitly; a simpler PaaS is sufficient for a working demo |
| Observability — tracing | LangSmith, or custom OpenTelemetry + Postgres trace log | Per-agent-hop tracing |
| Observability — metrics/dashboards | Prometheus + Grafana | Latency, token cost, throughput dashboards |
| Logging | Structured JSON logs (structlog) | Debuggability; ships to a log aggregator in production, stdout is sufficient for a portfolio deployment |
| CI/CD | GitHub Actions | Test, lint, and deploy pipeline |
| Secrets management | `.env` locally; a real secrets manager (AWS Secrets Manager / Doppler) if deployed | Basic security hygiene |
| Frontend (human dashboard) | React + Tailwind, or a lighter server-rendered option (FastAPI + Jinja/HTMX) | The dashboard is a differentiator; avoid over-investing frontend time relative to backend/agent quality |
| Tool exposure | FastMCP | Reuses the existing pattern from prior GitHub/Jira/email MCP server work |
| Testing | Pytest for unit/integration tests; a separate eval script for agent output quality | Code correctness and agent output quality are different kinds of correctness and need different tooling |

**Scope note:** standing up Kubernetes, Prometheus/Grafana, and a message queue simultaneously is a lot of infrastructure for a solo project to maintain and demo reliably. A pragmatic v1 cut is Postgres + Redis + FastAPI + Docker Compose + a simple custom observability dashboard — enough to demonstrate the architecture is *designed* for production, reasoned about explicitly in this document, even if the actual deployed instance runs on something simpler (e.g. Fly.io or Render) rather than a full K8s cluster. What matters in review is the ability to explain the tradeoff, not that every production-grade component was operated solo.

---

## 7. Success metrics

- Classification accuracy ≥ 85% on the eval set.
- RAG retrieval relevance ≥ 80% top-1 match on the eval set.
- Resolution quality (LLM-judge rubric) average score ≥ 4/5.
- Measurable eval-score improvement from baseline (naive single-prompt) to the tuned multi-agent pipeline.
- Human-edit rate (percentage of AI drafts a reviewer meaningfully changes) tracked and trending down over iterations.
- End-to-end latency from ticket ingestion to draft availability under a defined target (e.g., under 30 seconds).

---

## 8. Milestones

1. **Weekend 1** — Single-agent pipeline (triage only) with FastAPI + Pydantic structured output; deployed and reachable.
2. **Weekend 2** — Add RAG agent and resolver agent; wire up supervisor orchestration with LangGraph persistent state; add Postgres logging for messages and traces.
3. **Weekend 3** — Build the eval harness, run the naive-vs-multi-agent baseline comparison, add the MCP server wrapper, build the human-agent dashboard, write the README with architecture and metrics.

---

## 9. Risks and open questions

- **Email deliverability and spam filtering** for the outbound sending domain — needs proper SPF/DKIM/DMARC setup, or the whole loop is undermined.
- **Confidence threshold tuning** — thresholds for RAG relevance and resolver confidence are hand-picked initially; may need iteration once real eval data is available.
- **Cold-start knowledge base** — RAG quality depends entirely on the quality/coverage of the seeded knowledge base or docs; needs a reasonably realistic dataset to be a convincing demo.
- **Scope creep risk** — the temptation to add multi-channel support or live chat should be resisted for v1; those are separate, larger projects.

---

## 10. Demo client: LearnForge

To validate the system end to end (RAG ingestion, taxonomy configuration, agent pipeline, evals, and the human review dashboard), the project uses one fictional demo client rather than a generic/synthetic dataset with no internal consistency.

**LearnForge** — a subscription-based online video course platform (monthly/annual plans plus one-time course purchases). This client was chosen because its ticket volume naturally spans all three categories the system is designed to handle, without requiring an invented multi-vertical scope:

| Category | Examples |
|---|---|
| Payment issues | Failed/declined renewal charges, duplicate charges, disputed/unauthorized charges, refund eligibility |
| Subscription issues | Plan switching (monthly ↔ annual), cancellation behavior, free trial conversion, duplicate accounts |
| Website/technical issues | Videos not loading, black-screen playback, mobile app stuttering, caption/content bugs, access shown as locked after payment |

### Taxonomy configuration for this client

This is the concrete instantiation of the configurable taxonomy design in Section 5.3:

```yaml
categories:
  - id: payment_issue
    label: "Payment issue"
    description: "Failed charges, duplicate charges, disputed charges, refund requests"
  - id: subscription_issue
    label: "Subscription issue"
    description: "Plan changes, cancellations, free trial, account access tied to billing"
  - id: website_issue
    label: "Website / technical issue"
    description: "Video playback failures, app bugs, content access errors unrelated to billing"

urgency_levels:
  - id: low
    sla_hours: 48
  - id: medium
    sla_hours: 12
  - id: high
    sla_hours: 2
    escalation_required: true
```

### Demo knowledge base (RAG ingestion source)

The following documents were authored for LearnForge and serve as the ingestion source for the RAG agent, as well as the source-of-truth against which retrieval and resolution evals are scored:

- `refund_policy.md` — subscription and course-purchase refund rules, duplicate-charge handling, refund escalation thresholds (e.g. disputes and refunds over $200 require human approval)
- `payment_failure_policy.md` — the decline-and-retry (dunning) schedule, common decline reasons, what support can resolve directly vs. what must escalate
- `billing_subscription_faq.md` — plan details, plan switching, cancellation behavior, invoices, free trial mechanics
- `video_playback_troubleshooting.md` — step-by-step fixes for video load failures, black screens, mobile app issues, captions, and criteria for escalating to engineering instead of troubleshooting
- `account_access_help.md` — login/password issues, email changes, duplicate account merging, account deletion
- `resolved_tickets_sample.json` — 12 realistic resolved tickets spanning all three categories, each tagged with its expected source document; used both as supplementary RAG content and as the seed data for the retrieval and resolution eval sets (Section 5.9)

### Why a single demo client, not multiple

Section 5.3 and the earlier multi-client onboarding discussion establish that the taxonomy, RAG ingestion pipeline, and eval harness are all designed to be per-client/config-driven rather than hardcoded. For the purposes of building and demonstrating this project, however, evals and the demo walkthrough are scoped to LearnForge alone — this keeps the eval set internally consistent and avoids splitting limited review time across multiple thin knowledge bases. The multi-tenant onboarding flow (ingesting a second client's docs into an isolated namespace) remains part of the architecture (Section 5.3) but is not required to prove out the core agent pipeline and eval story.

