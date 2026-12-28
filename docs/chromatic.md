# Chromatic (draft, disabled by default)

Original daily visual film challenge in FilmBot: three horizontal chronological colour
bands, with four colour-similar film choices in a personal shuffled order. One attempt
per Lagos calendar day; a correct answer gives 100 points. Weekly score resets on Monday;
consecutive correct days form a streak. The daily answer is frozen before delivery.
No repeat until the available catalogue has been used, subject to catalogue changes.

## User commands

- /chromatic — today's challenge, or its result if already answered
- /chromatic_on — opt into a daily private reminder
- /chromatic_off — stop reminders immediately for future sends
- /chromatic_top — weekly top ten, anonymized random player labels (your own entry says You)

Default reminder 19:00 Lagos time. Delivery is bounded to 25 users per minute, with
a daily atomic claim before the Telegram send; a failed/uncertain send is not retried.
Users who already played are not sent another reminder that day. A subscription does
not affect access to regular FilmBot features. No donation points or donor privileges.

## Provider and storage

Cinechroma developer API: https://cinechroma.app/developers
Terms: https://cinechroma.app/developers/terms
Required attribution on question and result. No direct link to the revealing film page
until after an answer. API key stored server-side only; no raw provider data is logged,
committed, uploaded as artifacts, or published as a dataset. Private cache in MongoDB,
refreshed no more than weekly with provider updatedSince support and a one-hour cooldown
after failure. Each daily challenge stores the necessary private colour samples to ensure
a consistent challenge. Cache includes only sufficiently complete, identified film data.
Importer does not touch the production film collections or Exivum/D1 at all.

Initial access check was performed on an isolated branch with repository secret
CINECHROMA_API_KEY. The probe lists all provider titles and validates their barcode
metadata and colour sample quality in memory; output consists of aggregate counts and
decade distribution only. It fails unless at least 50 films can be normalized.
Workflow is manually repeatable after integration; normal branch pushes run only tests.

## Deployment (not part of this draft)

1. Confirm data use complies with Cinechroma terms. Game is free, independent of
   donations or donor perks. Seek provider's consent first if monetized or tied to
   a product that makes money from the data.
2. Merge only after active FilmBot indexing/recovery can tolerate a restart.
3. Add CINECHROMA_API_KEY to Render as a secret and CHROMATIC_ENABLED=yes,
   optionally CHROMATIC_NOTICE_HOUR=19 (0–23, Lagos).
4. Leave CHROMATIC_PUBLIC unset (administrator-only pilot; commands are hidden from the global menu). Deploy and test as an administrator. When provider-use conditions and live tests are satisfied, turn CHROMATIC_PUBLIC=yes for free public opt-in access. Inspect logs, privately test play,
   scoring, subscriptions and real reminder delivery. No existing users are enrolled.
5. To disable, remove CHROMATIC_ENABLED or set no, then deploy safely. No game writes
   or game handlers happen when disabled, and historical scores remain private.

Mongo writes go to four separate chromatic collections (cache, days, players, attempts).
No Cloudflare writes. Attempts are unique on the player+day _id; no double points.
The daily reminder is at-most-once rather than guaranteed, deliberately avoiding
duplicate Telegram messages after uncertain send outcomes.
