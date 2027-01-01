# Film catalogue repair workflow

One-time setup: deploy FilmBot from main with the mailbox worker. Create a separate
`FILM_REPAIR_MONGO_URI` repository secret for a MongoDB principal allowed to
find, insert, and update the database's `settings` collection only. Preserve the
existing read-only audit and website principal. `FILM_DB` is optional and defaults to
`moviebot`, as in the existing audits. No new Telegram credentials or public
HTTP endpoint are needed. Finish any interrupted repair before upgrading the
parser/repair engine; an old policy fingerprint cannot authorize a new engine.

Open Actions → Film catalogue repair → Run workflow (main):
1. `preview`, choose a scope. This queues a job for the live bot, not a database
   update to films/files. The same exact journal as Telegram is created.
2. `status` and `review` (token plus page) show progress and grouped proposed
   changes. Review never edits catalogue records.
3. `apply` with the exact token from the preview, after reviewing it.
4. If interrupted, `resume` with the same token. To stop, use `stop` with the
   exact workflow request ID, or the usual Telegram stop command. An unapplied
   preview can be discarded with the token.

The workflow prints a request ID. If the workflow wait expires while the bot is
running a repair, the job is still running. Check status rather than resubmitting.
A queued job expires after ten minutes if the bot is busy or unavailable.
Only one request may be queued/running. The bot makes all catalogue writes,
updates its existing search index and redirects, and takes the existing lock
shared by ingestion. Manual indexing is not interrupted. Existing Telegram
commands remain available.

If the bot is hard-killed while processing, its mailbox may still say running.
After verifying the old process is stopped, use `release-stale` with the exact
request ID only once its heartbeat is at least five minutes old. This does
not alter the repair journal or retry writes. Inspect status, then explicitly
resume using the journal's token. Do not release an active or uncertain process.

A deployed engine must match the workflow's fingerprint; a parser upgrade still
requires deployment, but repeated repairs with the same engine do not.

## Repository-triggered operation

A commit to main that changes only `ops/repair-request.json` triggers the same
workflow. Example: `{"action":"preview","scope":"prominent-promos"}`.
After reviewing the result, use `{"action":"apply","token":"<exact preview token>"}`.
The request file accepts only action, scope, and token; no credentials, arbitrary
commands or direct data updates. Each Git commit can submit at most once, even
if the Actions run is rerun. If the job was rejected or expired, inspect state
and commit a new request (a whitespace change is sufficient); do not replay an
old approval blindly. The existing manual dispatch path remains available.

### Selected yearless identities

The `identity-evidence` preview accepts 1–500 unique, exact ten-character
lowercase hexadecimal film IDs in the `sources` array (or comma-separated
manual workflow input). It examines only those identities. An unlocked
yearless video must have an explicitly dated filename matching its title,
no conflicting caption, and an existing unlocked dated destination with
independent matching video evidence. Undated, archive and ambiguous files
are held. Exact preview approval, source digests, and write-time checks
remain mandatory. No title or year inference from popularity.

Example committed request:
```json
{"action":"preview","scope":"identity-evidence","sources":["aaaaaaaaaa"]}
```

### Legacy multipart RAR archives

After deploying the matching repair engine, run a preview with scope
`multipart-archives` (or `/filmrepair multipart-archives`). This scans
yearless catalogue titles ending in an attached part number. The stored
RAR filename must prove the exact archive stem and the same part number.
Locked titles, conflicting captions, ordinary numbered films/episodes, and
uncertain uploader labels are held.

Explicitly dated `-YYYY-phonofilm.partN.rar` names additionally require
an existing dated destination with matching video evidence. A yearless
archive stays yearless; no release year is guessed. The journal retains
file IDs, filenames, locations, sizes and existing media references; only
the film association is moved. Complete, exact old part-title identities
redirect to the grouped title. Preview and apply remain separate.

The presence of sequential filenames cannot guarantee every volume is
available or that the archive is complete. No Telegram media is fetched
or deleted by this repair.
