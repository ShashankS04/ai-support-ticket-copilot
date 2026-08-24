# LearnForge Support — Review Console (frontend)

Human-agent dashboard for the [AI Support Ticket Copilot](../backend). It's a
React + TypeScript + Vite + Tailwind SPA that consumes the review API
(`GET /tickets`, `GET /tickets/{id}`, and the approve / edit / handle / release actions).

Two screens:
- **Queue** — tickets filtered by status (Needs review / Open / Handling / Resolved / All),
  sorted by urgency or age, with urgency + status badges and an "AI draft ready" marker.
- **Thread** — the full conversation; each AI message shows its triage classification,
  retrieval sources + relevance, resolver confidence, and the supervisor's routing reason.
  A pending draft can be **approved**, **edited & sent** (diffed + logged), or **handled
  manually** (which pauses the AI until you **release** it). When there's no AI draft to act
  on — a ticket the AI couldn't ground, or one you've taken over — a **reply composer** lets
  you write and send a message from scratch (and **Mark resolved** to close it).

## Prerequisites

- Node 18+ (developed on Node 20/24).
- The backend running and reachable on `http://localhost:8000` (from the copilot repo:
  `docker compose up --build`).

## Develop

```bash
npm install
npm run dev            # Vite dev server on http://localhost:5173
```

The dev server proxies `/api/*` to `http://localhost:8000` (see `vite.config.ts`), so there's
no CORS to configure — just have the backend up.

## Build

```bash
npm run build          # type-check + bundle to dist/
npm run preview        # serve the production build locally
```

## Run in Docker (standalone container)

```bash
docker compose up --build      # serves on http://localhost:5173
```

nginx serves the built SPA and reverse-proxies `/api/` to the backend via
`host.docker.internal:8000` (see `nginx.conf`). If you run the backend in the same Docker
network instead, point `proxy_pass` at its service name (e.g. `http://api:8000/`).

## How it talks to the backend

The browser always calls the `/api` prefix; that prefix is stripped and forwarded to the
FastAPI app — by Vite in dev, by nginx in prod. Override with `VITE_API_BASE` (see
`.env.example`) if you'd rather call the backend directly (needs CORS enabled on the API).

## Layout

```
src/
  api/         # fetch client, TypeScript API types, React Query hooks
  components/  # Badge / UrgencyBadge / StatusBadge, Layout, Spinner, ErrorBanner
  features/
    thread/    # MessageBubble, AiReasoning, ActionBar, EditDraftModal
  lib/         # formatting + label maps
  pages/       # QueuePage, ThreadPage
  main.tsx     # router + React Query provider
```
