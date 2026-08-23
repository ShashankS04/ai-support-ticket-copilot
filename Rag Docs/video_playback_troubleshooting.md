# Troubleshooting: videos won't play or load

## "The video won't load / just shows a spinning icon"

1. Refresh the page — this resolves the issue in most cases caused by a temporary session timeout.
2. Check your internet connection speed; LearnForge video requires a minimum of 2 Mbps for standard quality, 5 Mbps for HD.
3. Try lowering the video quality manually using the settings gear icon on the video player.
4. Clear browser cache and cookies for learnforge.com, then log back in.
5. If using a VPN or corporate network, some networks block LearnForge's video CDN (cloudfront-based). Try disabling the VPN or switching networks temporarily to confirm.

## "The video plays audio but no picture" or "black screen"

- This is most commonly caused by outdated browser hardware acceleration settings. Recommend the learner try:
  - Updating their browser to the latest version
  - Disabling hardware acceleration in browser settings, then restarting the browser
  - Trying a different browser (Chrome and Edge have the best compatibility; Safari on older macOS versions has known issues with our video codec)

## "It says 'this course is locked' but I have an active subscription"

- This is almost always a caching issue between the account/billing system and the content-access system, which sync every 15 minutes.
- Advise the learner to log out and log back in to force a refresh of their access token.
- If the issue persists more than 30 minutes after a successful payment, this should be escalated — it likely indicates the billing and content-access systems did not sync correctly.

## "Videos work on desktop but not on the mobile app"

- Confirm the learner has updated to the latest version of the LearnForge mobile app (iOS/Android) — video playback issues on mobile are frequently resolved in app updates.
- Downloaded/offline videos require re-downloading if the learner's subscription lapsed and was later reactivated; offline downloads are tied to an active entitlement check every 7 days.
- Known issue (as of March 2026): some Android devices running Android 12 experience playback stuttering on the native app; a workaround is to use the mobile browser version at learnforge.com instead until the next app update.

## "Video plays but subtitles/captions are missing or wrong"

- Captions are auto-generated for some older courses and may have accuracy gaps; this is a known limitation, not a bug, for courses published before 2025.
- Newer courses (2025 onward) have human-reviewed captions; if captions are missing entirely on a newer course, this should be logged as a content bug and escalated to the content team, not resolved as a user-side fix.

## When to escalate to engineering instead of resolving via troubleshooting steps

- Video fails to load for many learners simultaneously on the same course (possible CDN or encoding issue, not an individual account problem).
- Any report of billing showing "active" but content access showing "locked" for more than 1 hour after the sync window.
- Playback errors that include a specific error code (e.g., "Error 4002") — these should be logged with the exact code for engineering triage, not troubleshot generically.
