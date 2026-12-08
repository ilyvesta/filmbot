# Exivum FilmBot v5.2

Runtime files (upload to GitHub, top level only; same names replace the old ones):
`app.py config.py ctx.py handlers.py index.py normalize.py parse.py payload.py store.py ui.py film_rules.py film_upgrade.py media_info.py requirements.txt Dockerfile`.
The Dockerfile includes FFmpeg/FFprobe. Use the existing bot environment and database. No new environment variables or collections are required.
The top-level `test_*.py` files, `stub_pyrogram.py`, and `scripts/` are local regression tooling.

## Environment variables (unchanged)
Use the existing deployment environment: API_ID, API_HASH, BOT_TOKEN, ADMINS, FILE_CHANNELS, DATABASE_URI, and optional DATABASE_NAME, REQUESTS_CHANNEL and PORT. `REQUESTS_CHANNEL` is optional (empty = requests and reports DM your admins).
Force-join channels are NOT environment variables: set them inside the bot with `/forcesub`.

## Admin commands (private chat with the bot)
- `/index` resume every channel; `/index CHANNEL` one channel; `/index CHANNEL 12345` start at message 12345; `/indexstop`
- `/skipped` menu: Unreadable titles, Series, Look-alikes (paged, each with a link to the original post, plus a .txt export)
- `/dedupe` removes extra copies of the same film with exactly the same size, in rounds of 50,000
- `/forcesub add CHANNEL [invite link]`, `/forcesub remove CHANNEL`, `/forcesub list`, `/forcesub off` (up to 4 channels)
- `/purgeseries` counts series episodes saved as films and shows 10 names; deletes only after you confirm, in small batches
- `/setseries @username` sets the series bot; `/setsummary 08:00` (Lagos time) or `/setsummary off` for the daily summary
- `/stats /settings /requests /misses /alias /ban /unban /picks /customize /preview`
- `/reparse` and `/reparse dry` reprocess the indexed catalogue using 400-record batches and MongoDB bulk writes; film counts are reconciled once at the end. `/reparse skipped` rechecks unreadable channel posts (this mode necessarily fetches Telegram messages).
- Underscore-containing leading `@prefixes` are not automatically stripped. Register confirmed promo prefixes with `/addpromo` first; `/underscoreaudit [limit] [offset]` exports indexed filenames containing underscores for manual review (up to 50,000 per export). Use `/reparse dry` to inspect the proposed changes before a full `/reparse`.

Keep UptimeRobot on `/health` before you index: Render puts a service to sleep after 15 minutes without web
traffic, and background indexing doesn't count as traffic.

## Recent fixes: Stars payments, donation claims, and group searches

The payment/spam-fixes build updates `handlers.py`, `store.py`, and `ui.py`.

- **Stars payments:** records Telegram's charge ID so a redelivered payment is not processed twice; records Stars totals and payment counts for `/stats` and the daily summary; sends admins a private notification after a payment is processed.
- **Donation claims:** adds a 24-hour cooldown after a claim is declined. Admins can recover pending claims with `/claims`, decline with `/claim decline CLAIM_ID`, or approve with `/claim approve CLAIM_ID DAYS [bypass]`. The `bypass` argument explicitly requests force-join bypass.
- **Group search:** a group miss is silent and excluded from search/miss counters; the cleaned-query retry is skipped for misses in groups to reduce unnecessary indexing work. Successful group lookups remain available.

After deploying, restart the bot. These changes do not retroactively reconstruct Stars statistics for payments processed before charge-ID tracking was added.


## v5: deployment and new controls

Deploy the complete project with the Dockerfile (Python 3.12, FFmpeg/FFprobe), using the same environment variables and MongoDB database. If using Render's native Python runtime instead, FFprobe is not guaranteed available; the built-in MP4/MKV parser still works, but the Docker runtime is preferred. Do not start a second live worker or automatically reparse the catalogue. No production data was changed by this build.

- Delivered indexed videos have a Media Information button. Inspection uses bounded partial retrieval, initially 128 KiB where raw Telegram ranges are supported, with a 24 MiB total application request budget, a 90-second deadline and one active inspection. No full-file fallback or persistent video storage. Live Telegram transport remains unverified.
- `/parserrules` (also in Settings): add/delete a single release token, disable/enable an optional marker, and save exact filename title/year exceptions. `/testparse FILENAME` is read-only. `/reparse dry` previews the existing catalogue without changing it. Register confirmed promo prefixes with `/addpromo IM | MSPmoviesOffl`; unregistered underscore-containing prefixes are deliberately retained.
- `/filmids TITLE` or `/filmids FILM_ID`: find stable IDs and sample file IDs. `/settitle FILM_ID NEW_TITLE`, `/setyear FILM_ID YEAR` (or `-`) and `/locktitle FILM_ID` preserve the existing identity and lock it. `/unlocktitle FILM_ID` is refused while the corrected title/year differs from the original hashed ID: restore that original identity first to prevent a catalogue split. No automatic merging of films.
- `/reparsefile FILE_UID [dry|apply]` and `/reparsefilm FILM_ID [dry|apply]` default to read-only, preserve locks, and leave known look-alike conflicts untouched. Targeted film reparse is limited to 500 records. Existing full `/reparse` remains an explicit write operation; use dry first and avoid it for isolated fixes.
- `/index CHANNEL [FROM [TO]]` supports manually indexing an accessible channel outside FILE_CHANNELS after membership/history checks. Only configured channels are automatically monitored. Catch-up scans bounded overlapping ranges (up to 1,000 IDs per channel per cycle); large sparse gaps may still require manual indexing.
- `/dbsize` shows application database data and index totals, plus files/films/skips breakdown. Atlas quota applies to the cluster. `/catalogueaudit` and `/duplicatepreview` are read-only, bounded samples, not an exhaustive migration audit.
- Heartbeat logs include memory, event-loop lag, queue size and connection status. Automatic indexing batches metadata and serialises the duplicate check within this bot process. Keep only one worker active; cross-process look-alike uniqueness is not guaranteed by MongoDB.

See `CHANGELOG-v5.md` for exact test results, known baseline failures, validation limitations and changed files.

## v5.1 media update

- Raw Telegram ranges start at 128 KiB and grow to aligned requests up to 1 MiB; failed larger requests shrink and switch same-DC endpoint.
- MP4 top-level atom offsets and MKV element sizes / validated SeekHead targets avoid sequential media payload retrieval.
- 120-second overall deadline; 24 MiB application request budget including retries; one active inspection; no full-file fallback.
- Verified complete MKV tracks can be returned if duration retrieval fails. Duration is explicitly unavailable when not verified.
- Legacy stream fallback remains unchanged apart from deadline. No new dependencies, environment variables or database changes.
- Tests use simulated Telegram sessions; latency regression estimates 2.5 seconds per request rather than waiting on real network. Live Telegram and Docker not verified. No incremental progress UI added; acknowledgement reflects new deadline.
- Targeted suite: 10 passed. Full suite: 154 passed, 17 existing failures (same count as v5).


## Supporter and Media Information update

- Home and Donate always offer Supporters Wall, even when empty. Active supporters may opt in/out; the wall uses their Telegram display name, not payment details. Existing Mongo query cap of 100 names remains; pages show 10 names. Group search replies identify active supporters with a star and their display name; this does not modify Telegram user tags. Wall consent and group recognition are separate.
- `/supporters` opens the wall; `/request` opens a supporter-only custom request prompt; `/donationclaim` opens the user's pending claim. Reply specifically to the bot-authored prompt. Ordinary private text remains search text, even with a pending claim. Ignore the prompt to stop the workflow; old prompts may still be replied to explicitly. Donor/admin correspondence is only relayed when explicitly addressed to an authorized prompt (or an existing admin claim card). No automatic approval.
- `/request`: one title per line, max 20 per batch, 80 characters per title; additional batches allowed without a daily quota for active supporters. Existing request storage, duplicate detection and admin review actions are used. Series users can use Season N Episode N or S01E02. Regular users retain the existing request path. Admin title text is copyable monospace.
- `/donor claims` lists up to 20 pending claims; `/donor claim CLAIM_ID` opens a specific claim for review. Verify the payment independently; historical submitted flags may not mean a receipt was delivered. A donor can send proof again as an explicit follow-up using `/donationclaim`. No existing records automatically resolved, migrated or deleted.
- Media report uses existing retrieved data only. MKV omitted language is marked English (container default), explicit undefined remains Unknown unless an unambiguous track name identifies a language; MP4 unspecified remains Unknown. Duration seconds, average bitrate, audio channels/sample rate, codec/track names, optional flags, aspect/bit depth and container technical details are shown only when available. Existing range retrieval, fallback probe behavior, budget (24 MiB), 120s timeout and single inspection are unchanged. No extra probing or downloads. No new packages, collections or environment variables.
- Deploy from repository root using existing Dockerfile, configuration and database(s). No catalogue reparse needed. Check wall opt-in/out, normal search with a pending claim, explicit donor follow-up, custom requests, supporter group reply and media info after deployment. Live Telegram, payment settlement, Atlas and Docker integration were not verified locally.

### v5.3 caption, digest and performance maintenance

FilmBot now reads compatible caption evidence alongside filenames and saves up to 512 characters of eligible caption lines in the optional `cap` file field for later reparsing. Existing records are unchanged until reprocessed. `/reparsefile FILE_UID` and `/reparsefilm FILM_ID` fetch the original Telegram post where available (preview by default; use `apply` after review). `/reparse promo TOKEN` previews only matching stored filenames/caption evidence; `/reparse promo TOKEN apply` applies a fresh matching scan. `/perf` shows local process timing, variant cache and pending popularity counters. Digest posts are unnumbered, grouped by three, with unbracketed years. See CHANGELOG-v5.3.md for trade-offs and validation.

## FilmBot v6 catalogue repair (development)

One deployment after the external audit and regression checks. No startup reparse or automatic merge. The bot never calls TMDB. The reviewed `verified-movie-identities.json` is validated at preview; a mapping must match a live unlocked source and target and the exact source-file fingerprint. All source files must independently supply the same explicit title/year, including at least one video on each side, and TMDB must return one exact production with that release year. Weak or competing identities remain review-only. The external GitHub Actions workflow requires repository secrets `FILM_MONGO_URI` (prefer a read-only Atlas user) and `TMDB_READ_TOKEN`; optional repository variable `FILM_DB` defaults to `moviebot`. It produces a report and candidate manifest, not a database migration. Never post credentials into chat or commit them.

`/filmrepair identitymap` counts validated mappings. `/filmrepair all` (alias `/filmrepair preview`) scans all film identities and their files plus all retained unreadable skips, using bounded internal pages and durable per-group plans without a global action cap. Oversized identities are checked in file pages; approved TMDB mappings remain individually bounded by manifest policy. One approval applies all recorded groups. A stopped scan can resume without restarting. `/filmrepair review PAGE` shows ten actions; `/filmrepair apply TOKEN` explicitly approves the entire preview; `/filmrepair status`, `/filmrepair stop`, `/filmrepair resume` and `/filmrepair cancel` (stopped, no pending write; not undo). Preview saves a plan but does not alter catalogue rows. File moves preserve Telegram IDs, file metadata and all existing variants; skipped recovery re-fetches post metadata and checks identity before inserting. Series, nonmedia, unknown handles, locks, conflicting years/captions and changed evidence are held. No automatic dedupe or series purge. Counts are recomputed on each affected identity, and a pending journal permits idempotent recovery. Retired sources are archived in settings; only unambiguous complete same-title moves receive redirects. Historical popularity is archived rather than artificially summed. Ambiguous polluted identities cannot safely redirect to one film. Retired links resolve only in FilmBot, not in the website's separate sync database. One running bot worker only; do not run competing catalogue maintenance. Existing look-alike and series skip caps mean historical omissions are not exhaustive.

The completed external audit (6,593 groups, 5,398 requests) yielded zero whole-group mappings under the strict policy. Unique TMDB matches alone do not prove yearless files. Individual same-title files with explicit matching year may move to an existing unlocked dated identity; genuinely yearless siblings stay in place. No external requests at runtime.

## FilmBot v6.1 — targeted repairs and native Telegram experience

The bundled registry contains 524 exact file candidates: 358 dated title aliases, 135 channel-specific timestamp repairs, and 31 dated promotional identities. The Godfather Part II timestamp candidate points directly to the canonical destination, not an intermediate alias. These are frozen file snapshots, not changes to the parser or future-ingestion rules. Each preview checks original UID, source identity, filename, extension, caption, channel, message ID, size, counts, locks and existing destination. Changes are held, not guessed. No automatic writes at startup.

Run /filmrepair targeted for a combined preview, or /filmrepair aliases, /filmrepair timestamps, /filmrepair promos separately. Approve once with the exact token after reviewing; /filmrepair audit checks counts and orphan references read-only. Do not repeat the full scan just for these corrections. Existing completed plan documents are removed when a new preview starts; retired source identity archives remain. No video deletion, deduplication or new parser rule.

The home screen retains customized welcome text/images, configured community links, support features and Discover lists. Trending and recent titles use existing catalogue queries; Surprise Me uses curated picks or the bounded existing discovery lists. Recent activity is private, in-memory, limited to 20 titles for up to 2,000 users and resets on restart. Preferences persist a compact-card setting; default rich cards do not change file selection. Group file delivery is unchanged. Film IDs remain admin-only.

The bundled movie-metadata.json was produced offline by GitHub Actions: 1,000 exact title/year matches from 1,433 checked, no Mongo writes, no runtime TMDB key required. It is a static first pilot (no automatic demand-driven growth or periodic refresh in this release). Metadata is matched again against the live title/year before rendering. No image files are downloaded to Koyeb; Telegram receives the w342 URL or a reused bot-local file ID. References are kept in bounded RAM and reset on restart. One in-flight photo request, five-second timeout, five-minute failure backoff, text fallback. No extra user clicks. /metadata shows coverage and runtime photo counters; /metadata off disables rich cards, /metadata posters off keeps text metadata but disables poster sends. This product uses the TMDB API but is not endorsed or certified by TMDB. Live Telegram rendering, real Koyeb RAM/latency and attribution/licensing compliance must be confirmed before wider rollout.
