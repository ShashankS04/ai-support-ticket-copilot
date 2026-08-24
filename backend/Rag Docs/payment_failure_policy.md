# LearnForge payment failure and dunning policy

**Last updated:** March 2026

## What happens when a payment fails

1. **Day 0** — Card is declined at renewal. Learner receives an email notification immediately with a link to update payment details. Access is not interrupted yet.
2. **Day 1–3** — Automatic retry attempt #1. If it fails, a reminder email is sent.
3. **Day 4–7** — Automatic retry attempt #2. If it fails, the account enters "grace period" status — a banner appears in the learner's dashboard, but course access continues.
4. **Day 8–10** — Automatic retry attempt #3 (final). If it fails, the subscription is downgraded to a free/limited tier and premium course access is suspended. Progress and certificates already earned are preserved.
5. **Day 30** — If payment has still not been resolved, the account is fully paused. Reactivating requires updating payment details and manually resubscribing; no charge occurs automatically after this point.

## Common decline reasons and what they mean

- **Insufficient funds**: the card issuer has declined due to available balance. Advise the learner to check their account or use a different card.
- **Expired card**: LearnForge does not automatically detect expiry in advance; the learner must update their card manually before the next renewal.
- **Bank flagged as suspicious**: some banks block recurring charges from new merchants automatically. Advise the learner to contact their bank to authorize LearnForge as a merchant, or use a different payment method.
- **Card issuer network error**: a transient failure unrelated to the learner's account. A retry within 24 hours often succeeds without any learner action.

## What support/AI can do directly

- Manually trigger a retry attempt if the learner confirms they've updated their payment method (does not require human approval).
- Extend the grace period by up to 5 additional days for learners who report they are actively resolving a payment issue with their bank (does not require human approval).
- Waive a single late/failed-payment fee if one was applied to the account (does not require human approval; LearnForge does not currently charge failed-payment fees by default, but some legacy plans do).

## What must be escalated to a human

- Any request to retroactively restore access lost due to non-payment beyond the standard 30-day pause window.
- Any learner disputing that a charge attempt occurred at all (possible fraud or unauthorized card use) — must be escalated immediately and not resolved by the AI system.
- Repeated payment failures (3+ billing cycles) — flagged for manual account review rather than continued automated retries.
