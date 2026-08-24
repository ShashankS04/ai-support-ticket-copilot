# Real email testing with Mailgun (no domain needed)

End-to-end test of the whole app with real email — a customer emails in, the pipeline runs,
and the AI reply is delivered back to their inbox — using a **free Mailgun sandbox domain**
(no domain purchase). The app already has the adapters:

- **Inbound:** `POST /inbound/mailgun` maps Mailgun's multipart webhook → the pipeline.
- **Outbound:** `EMAIL_PROVIDER=mailgun` sends via the Mailgun API.

## 1. Mailgun account (2 min)

1. Sign up at mailgun.com. You get a sandbox domain like `sandbox<hex>.mailgun.org`.
2. **Authorized Recipients:** the sandbox only *sends* to addresses you authorize. Add your
   own inbox (e.g. your Gmail) and click the confirmation link Mailgun emails you.
3. Copy your **API key** (Send → Domain settings → API keys) and the **sandbox domain**.

## 2. Expose your local app (the webhook needs a public URL)

Mailgun POSTs to a public URL, but the app is on `localhost:8000`. Start a tunnel:

```bash
# either
ngrok http 8000
# or
cloudflared tunnel --url http://localhost:8000
```

Copy the public URL it prints, e.g. `https://abcd-1234.ngrok-free.app`.

## 3. Point the app at Mailgun

Add to `.env` (then restart — env is read at process start; no image rebuild needed):

```ini
EMAIL_PROVIDER=mailgun
MAILGUN_API_KEY=key-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MAILGUN_DOMAIN=sandbox<hex>.mailgun.org
# US accounts: https://api.mailgun.net (default) · EU: https://api.eu.mailgun.net
MAILGUN_BASE_URL=https://api.mailgun.net

# IMPORTANT: the reply-to alias domain MUST be the Mailgun receiving domain so replies
# thread back to Mailgun. Point support_domain at the sandbox, and send from it.
SUPPORT_DOMAIN=sandbox<hex>.mailgun.org
EMAIL_FROM=LearnForge Support <support@sandbox<hex>.mailgun.org>
```

```bash
docker compose up -d api worker      # restart to pick up the new env
```

## 4. Create the inbound Route

Mailgun dashboard → **Receiving → Create Route**:

- **Expression:** `match_recipient(".*@sandbox<hex>.mailgun.org")`  (catch-all, so the
  per-ticket `ticket+<id>@…` aliases are captured too)
- **Action:** `forward("https://<your-tunnel>/inbound/mailgun")`
- (Optional) also `store()` so you can inspect messages in Mailgun.

## 5. Test the round trip

1. From your **authorized** inbox, send an email to
   `support@sandbox<hex>.mailgun.org` — e.g. subject "Charged twice", body "I was billed
   twice for my annual plan, please refund the duplicate."
2. Watch it flow:
   ```bash
   docker compose logs -f worker    # pipeline.start → job_done
   docker compose logs -f api       # inbound.received, email.sent (backend=mailgun)
   ```
3. Open the dashboard at http://localhost:5173 → the ticket appears (auto-resolved, or in
   **Needs review** if it escalated). The AI reply lands in **your inbox**.
4. **Reply to that email.** Because the reply-to is `ticket+<id>@sandbox…`, Mailgun's
   catch-all route forwards it back to `/inbound/mailgun`, the ticket reopens, and the
   pipeline answers in context — a full multi-turn conversation over real email.

## Notes

- **Sandbox limits:** sends only to authorized recipients; fine for a solo demo. A verified
  custom domain removes the limit (and needs DNS records).
- **Signature verification:** Mailgun signs webhooks (`timestamp`/`token`/`signature`). For a
  local demo over a private tunnel this is skipped; add HMAC verification before any public
  deploy.
- **Inbound-only alternative (no Mailgun account):** keep `EMAIL_PROVIDER=log` and point a
  dedicated email-to-webhook service (CloudMailin / inbound.new) at `/inbound/email` with a
  small payload map — the reply then shows in the dashboard thread + worker logs instead of a
  real inbox.
```
