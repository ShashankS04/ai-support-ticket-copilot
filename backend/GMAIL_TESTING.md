# Real email testing with your Gmail (no domain, no third-party service)

Gmail has no built-in "new email → webhook", but a **Google Apps Script** in your account can
poll for new support mail and POST it to the app's `POST /inbound/email` webhook. Free, no
domain, no extra signup. The AI reply shows in the dashboard (and, if you wire outbound, can
be delivered back).

```
Gmail inbox ──(Apps Script, polls every 1 min)──▶ POST /inbound/email ──▶ pipeline ──▶ dashboard
```

## 1. Scope which emails count as "support" (Gmail filter)

So the script doesn't touch your personal mail, use **plus-addressing** + a label:

1. Gmail → Settings (⚙) → **See all settings → Filters and Blocked Addresses → Create a new filter**.
2. **To:** `YOURNAME+support@gmail.com`  (Gmail delivers plus-addressed mail to your inbox).
3. **Create filter → Apply the label:** create a label named `Support`.
4. Now any mail sent to `YOURNAME+support@gmail.com` gets labeled `Support`.

## 2. Expose your local app

```bash
ngrok http 8000        # or: cloudflared tunnel --url http://localhost:8000
```
Copy the public URL, e.g. `https://abcd-1234.ngrok-free.app`.

## 3. Create the Apps Script

1. Go to **https://script.google.com → New project**.
2. Paste the code below, and set `WEBHOOK_URL` to `https://<your-tunnel>/inbound/email`.
3. **Run** `pollGmail` once → approve the Gmail + external-request permissions.
4. **Triggers** (clock icon) → **Add Trigger** → function `pollGmail`, event source
   *Time-driven*, *Minutes timer*, *Every minute*.

```javascript
/** Gmail → Support Copilot inbound bridge. Polls labeled mail, POSTs to the app webhook. */

const WEBHOOK_URL = 'https://YOUR-TUNNEL/inbound/email'; // <-- your ngrok/cloudflared URL
const SEARCH_QUERY = 'label:Support is:unread';          // only new, labeled support mail
const MAX_THREADS = 20;

function pollGmail() {
  const threads = GmailApp.search(SEARCH_QUERY, 0, MAX_THREADS);
  for (const thread of threads) {
    for (const msg of thread.getMessages()) {
      if (!msg.isUnread()) continue;      // process only new messages
      try {
        postMessage_(msg);
        msg.markRead();                   // mark as processed
      } catch (e) {
        console.error('Failed for ' + msg.getId() + ': ' + e);
      }
    }
  }
}

function postMessage_(msg) {
  const raw = msg.getRawContent();
  const references = header_(raw, 'References').split(/\s+/).filter(Boolean);
  const payload = {
    from_email: extractEmail_(msg.getFrom()),
    recipients: splitAddresses_(msg.getTo() + ',' + msg.getCc()),
    subject: msg.getSubject() || null,
    body: (msg.getPlainBody() || '').slice(0, 8000) || '(no content)',
    message_id: header_(raw, 'Message-ID') || null,
    in_reply_to: header_(raw, 'In-Reply-To') || null,
    references: references,
  };
  const res = UrlFetchApp.fetch(WEBHOOK_URL, {
    method: 'post',
    contentType: 'application/json',
    headers: { 'ngrok-skip-browser-warning': 'true' }, // bypass ngrok's browser-warning page
    payload: JSON.stringify(payload),
    muteHttpExceptions: true,
  });
  console.log('POST ' + res.getResponseCode() + ' — "' + payload.subject + '"');
}

function header_(raw, name) {
  const re = new RegExp('^' + name + ':\\s*(.*(?:\\r?\\n[ \\t].*)*)', 'im');
  const m = raw.match(re);
  return m ? m[1].replace(/\r?\n[ \t]+/g, ' ').trim() : '';
}

function extractEmail_(s) {
  const m = s.match(/<(.+?)>/);
  return (m ? m[1] : s).trim();
}

function splitAddresses_(s) {
  return s.split(',').map(extractEmail_).filter(Boolean);
}
```

## 4. Test it

1. From any account (even the same Gmail), send an email to `YOURNAME+support@gmail.com`
   — subject "Charged twice", body "I was billed twice for my annual plan, please refund."
2. Within ~1 min the trigger fires → watch `docker compose logs -f api worker`
   (`inbound.received` → `pipeline.job_done`).
3. Open http://localhost:5173 → the ticket appears, classified, with the AI's draft/decision.

## 5. Complete the loop — deliver the AI reply back (Gmail SMTP)

So the AI reply actually lands in the customer's inbox (not just the dashboard), send outbound
through your Gmail via SMTP.

1. Enable **2-Step Verification** on your Google account, then create an **App Password**
   (Google Account → Security → App passwords) — a 16-char password for "Mail".
2. Add to `.env` and restart:
   ```ini
   EMAIL_PROVIDER=smtp
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=YOURNAME@gmail.com
   SMTP_PASSWORD=your-16-char-app-password
   EMAIL_FROM=LearnForge Support <YOURNAME@gmail.com>
   # Route the customer's reply back into the labeled inbox the bridge watches:
   OUTBOUND_REPLY_TO=YOURNAME+support@gmail.com
   ```
   ```bash
   docker compose up -d api worker
   ```

Now the full loop runs on Gmail alone:

```
you email  ──▶ Gmail (label: Support) ──Apps Script──▶ /inbound/email ──▶ pipeline
     ▲                                                                        │
     └──────────── Gmail SMTP (reply, Reply-To: you+support) ◀── auto-send / human approve
```

The AI's reply arrives in your inbox; **replying to it** (To = `you+support@gmail.com`) gets
re-labeled `Support`, re-ingested by the bridge, and answered in context — a real multi-turn
conversation over email, no domain.

## Notes

- **Threading / multi-turn:** the inbound bridge forwards the real `Message-ID` / `In-Reply-To`
  / `References` headers, and the SMTP sender sets + stores its own `Message-ID`, so replies
  match the same ticket via the app's header matcher.
- **"Processed" marker:** the bridge uses *unread → mark read*. If you open a support email in
  Gmail before the poll runs, it's skipped — fine for a controlled demo.
- **Gmail limits:** ~100–150 sends/day on a free account — plenty for a demo.
- **Real-time alternative:** the "proper" Gmail webhook is the **Gmail API `users.watch` +
  Google Cloud Pub/Sub push** to your endpoint — instant, but needs a GCP project, a Pub/Sub
  topic, and OAuth. Apps Script polling is far simpler for a demo; Pub/Sub is the upgrade path.
```
