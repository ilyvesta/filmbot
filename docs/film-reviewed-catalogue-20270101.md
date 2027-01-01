# Reviewed catalogue repair — 2027-01-01

Staged only. No production writes, deployments, or repair mailbox requests were made for this audit.

- 407 distinct Mongo film identities inspected (240 previously reviewed, 167 other identities) and 651 distinct source filename records.
- 31 additional suppression mappings, covering 40 source files. Dated canonical targets had at least 10 indexed files and an independently corroborating video filename. Seven candidate mappings held, including a malformed canonical spelling (© Sky High), technical placeholders, and inadequate target evidence.
- All 356 rules have an explicit recovery ceiling. For 24 formerly uncapped rules, use the smaller of recorded historical and current source counts. For the other 216, the complete current file inventory and exact unchanged source identity establish the baseline; earlier audited counts were not available, so historical growth cannot be inferred. No source's existing threshold was raised.
- The website's 50-row recent suspect-pending sample returned 31 corresponding Mongo identities; 19 no longer existed in Mongo when checked. The matched sample returned no rows for the queried indicators. This is a bounded check, not a database-wide correctness claim.
- A source-side dry replay of the currently inspected rules returned 71 candidate groups / 119 files; this is not an executable preview because older destinations and live file fingerprints must be rechecked. A source that grows beyond its ceiling remains eligible for review rather than automatic suppression; automated metadata enrichment stays blocked while its reviewed canonical target survives.

## Consolidated preview after the staged bot release is running

Use Telegram admin command `/filmrepair reviewed-catalogue` or GitHub Actions **Film catalogue repair** with action `preview`, scope `reviewed-catalogue`. No additional IDs are required. Do not submit a committed automatic request during the staged audit.

The engine scans exactly the reviewed manifest IDs, checks the current source title/year/lock and ceiling, requires the complete file group to match the dated destination, checks extension and caption evidence, requires at least one source video and a target with at least ten files plus corroborating video evidence. Every proposed file is fingerprinted. Groups with conflicting/insufficient evidence are held intact. No new productions are created. The preview cannot change film or file records.

Review the exact token and group pages before approval. Apply uses the existing journal, current source fingerprint and destination checks. An unchanged, fully moved group can retire its empty identity with a preserved redirect; no Telegram media is deleted and no same-size deduplication is performed. Any partial or changed group is not retired. If the deployment or manifest changes, discard the stale preview and generate a new one.

Keep `multipart-archives` separate, since those files require different archive-volume evidence. Do not run both previews concurrently. The previously staged archive fix is not executed by this scope.

## Enriched-title follow-up

Read-only snapshot: 1,068 matched movie titles, five duplicate provider-ID pairs.
133 deliberately scattered/low-count identities checked in MongoDB (432 sampled
file-metadata rows). All sampled title/year pairs agreed with their D1 entry;
one confirmed mixed uploader identity did **not** agree with its file evidence.
The identity `Mj (2013)` contains Krrish 3 and Percy Jackson Sea of Monsters.
Both dated targets have more than 10 files and corroborating video filenames.
The consolidated preview rechecks both files, caps the source at two records,
and will never create a redirect from the mixed identity. Five already-reviewed
provider aliases now have exact dated parser mappings, including a narrowly
scoped independent-caption check for OM Operation Mole. Two explicit uploader
handles identified in otherwise correct source groups were also added; bare
words are not stripped. No live catalogue changes were made in this follow-up.

## Low-count scattered follow-up

Sixteen distinct hash ranges, 224 low-count film identities (436 file records),
plus 49 targeted uploader-family identities (109 file records), with overlap
deduplicated: 271 distinct source identities and 541 distinct file records.
The dated HN_ form requires technical release evidence, and the tagged
@Mc_Paradiso form requires a dated media filename. Plain HN and undated
filenames remain untouched. Added 34 exact suppression/repair mappings
(75 source files) after complete source-group and independent destination
video checks; 390 rules in total. Source replay passed all 75 files.

Held technical-only identities without an unambiguous historical redirect,
series episode files, insufficient target groups, undated evidence, and
A Quiet Place Part 2 / Part II pending canonical family review. These were
not deleted or redirected. Film and website manifests must remain identical.

## Dragon Ball film discovery audit

253 live matching title identities / 351 file metadata records. 185 identities
were confirmed to hold numbered episodes using complete group evidence, plus
three text-only franchise listings. Exact title/year/source-count guarded
non-film exclusions are read-only, separate from the move manifest, and reopen
on count growth or identity change. No episode file is deleted, merged into a
movie, redirected, or migrated across bots. Future observed episode filenames
are classified as series; numbered theatrical movie names remain films.
One fully dated Dragon Ball Evolution variant is ready to consolidate into
Dragonball Evolution (2009). Regional-year, undated movie-number variants and
uncertain specials were held, not guessed.
