# FilmBot v6.5 — deployment and Digest activation

## Release sequence
1. Verify the release-preflight workflow on `v6.5-digest`. Both regression and cache checks must pass.
2. Deploy that tested branch to the existing Koyeb service; keep the current environment and database settings. No TMDB token is needed on Koyeb. Do not run the old and new bot simultaneously.
3. Check `/health`, perform a private and group search, navigate image/season/quality/files, and open /digest. Verify the configured channel and a preview; inspect popularity ordering.
4. Check the runtime marker in `film_digest_control` and run the release preflight again. Enable the 1 PM control as desired. The first publication after deployment can be automatic when publishing is enabled.
5. Merge the tested release into the default branch only when ready for deployment. GitHub cron runs only from workflows on the default branch. Keep the worker checkout ref (`v6.5-digest`) at the tested revision. Activate the schedule refresh by setting repository Actions variable `VESTA_FILM_SCHEDULE_ENABLED` to `true`.
6. Add repository Actions secret `FILM_DIGEST_BOT_TOKEN` (same existing bot token as Koyeb; never paste in logs/chat). Database write credentials: FILM_DIGEST_MONGO_URI. The token must match the registered deployed bot ID. After preflight confirms that identity, set `VESTA_FILM_DIGEST_FALLBACK_ENABLED` to `true`. The backup checks at 13:11 / 13:41 Lagos are best-effort.
7. Validate the first actual daily publication and private briefing. Neither a successful preview nor a cache write proves Telegram delivery.

## Operational safeguards
- Cache-only refresh: `v65-digest-tests.yml`. Fallback: `v65-digest-fallback.yml`. Both can be manually run from Actions once on default branch.
- The release monitor and fallback share a small MongoDB control collection; no permanent identity changes.
- Unknown popularity scores sort after scored entries. Ambiguous titles remain under review.
- Never automatically retry an ambiguous Telegram outcome. Check the channel and the daily publish claim first. A pending/review claim blocks another send.
- To pause publishing, turn off the master publishing control in /digest; to pause only the deadline, use the deadline toggle. Disable the GitHub fallback variable before rolling back the runtime, even if the old runtime marker remains in MongoDB.
- No keepalive traffic or paid Koyeb upgrade is required by this design. GitHub cron may run late; exact delivery and private briefing depend on service availability.
- Stale cache is not proof of missing releases. Refresh the cache before relying on schedule discovery.

## Rollback
Disable fallback and schedule variables first. Redeploy the previous known-good branch. Keep the cache and publication records; do not clear claims to force a retry. Check the channel before any manual recovery.
