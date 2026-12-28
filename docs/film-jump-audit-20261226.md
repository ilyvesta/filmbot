# Stratified jump audit — 26 Dec 2026

[Read-only run 52001330565](https://github.com/ilyvesta/filmbot/actions/runs/52001330565), on branch film-jump-audit-20261226, compared the deployed parser pinned at b5afc3b796ad1b0ebb1ec2222ceda0a1c56d7673 with draft cdab9714bef4fb3f4d58c3ccacb86b2970017046.

- 5,981 unique files from 4,245 selected or represented film IDs. 400 newest timestamped identities, 400 oldest timestamped identities, 90 identities from each of 16 independently offset hashed-ID buckets, 320 punctuation/header identities, and 1,800 random files. Cohorts overlap; hashed-ID order is NOT chronological. Oldest timestamped sample approx 69 days old; older records lacking timestamps can still occur in ID jumps/random selection.
- Newest sample: 729 file observations, 281 leading-prefix differences already corrected by prior draft, 62 remaining candidate file observations. Random-file sample: 1,800 observations, 34 unknown prefix candidates, 17 series-like observations, 65 other title differences. Not a complete census or population rate.
- Unique observations: 373 candidate prefix files, 220 candidate families (candidate families can overlap), 26 forms with at least 2 source identities corroborated by existing independent dated target video. Explicit prefix/caption/extension guard remains conservative. 64 known-prefix group checks; 35 groups / 62 files had complete evidence; no actual repair preview or apply.
- 154 other title differences, 35 year differences, 62 explicit caption differences, 156 series-like files, 30 unknown/nonmedia extensions, 18 unreadable filenames. Many are historical or deliberate; not automatically errors. Oldest timestamp cohort had 124 series-like observations, versus 17 in random files. Currently existing setting controls series exclusion. Do not delete/migrate these records without a separate explicit evidence review.
- Follow-up read-only query of 67 corroborated source identities, 124 file samples, against live parser config. Updated code reproduced the expected title/year on 120; the remaining four are MJ-prefixed variants of the same Transformers film (only one confirmed production). Keep MJ bare unrecognised. 111 files passed the per-file prefix proof, nine retained caption/extension/lock holds, four retained no-verified-prefix holds. NOT an approved repair or proof of complete groups for all 111.
- Guard 15 exact domain host/suffix pairs (one has both dot and underscore forms) plus 9 specific corroborated joined labels or explicitly tagged handles. Preserve pre-existing longer labels first; protect plain titles/unknown labels and require date/release evidence. KDG requires the observed Kmovie marker. Exact series-specific source header with explicit episode marker now normalizes the one-digit form, e.g. Radio Romance E4. No global E4 or trailing-number rule.
- Local selected tests: 50 passed (including 4 standalone audit tests). No Mongo catalogue writes, D1 writes, Telegram posts or deployment. Keep draft PR #11 unmerged until recovery can be paused safely.

| Candidate form | File observations | Source identities | Independently corroborated identities |
|---|---:|---:|---:|
| bare_delimited: www_1tamilmv_art | 43 | 32 | 21 |
| bare_delimited: www_1tamilmv_pw | 28 | 24 | 20 |
| bare_delimited: www_1tamilmv_one | 25 | 17 | 16 |
| bare_delimited: newrelease | 12 | 6 | 6 |
| bare_delimited: www_1tamilmv_vin | 15 | 5 | 5 |
| bare_delimited: www_1tamilmv_email | 8 | 4 | 4 |
| bare_delimited: www_tamilmv_city | 4 | 4 | 4 |
| bare_delimited: mm | 7 | 4 | 3 |
| bare_delimited: cg | 8 | 3 | 3 |
| bare_delimited: www_1tamilmv_nl | 9 | 3 | 3 |
| bare_delimited: www_1tamilmv_org | 4 | 3 | 3 |
| bare_delimited: www_moviezcorner_ga | 3 | 3 | 3 |
| bare_delimited: www_tamilmv_bid | 3 | 3 | 3 |
| bare_delimited: www_tamilmv_mx | 3 | 3 | 3 |
| bare_delimited: www_tamilrockers_by | 3 | 3 | 3 |
| bare_delimited: kdg | 8 | 6 | 2 |
| at_underscore: cvm | 2 | 2 | 2 |
| at_underscore: jesseverse | 4 | 2 | 2 |
| bare_delimited: dsg | 2 | 2 | 2 |
| bare_delimited: mj | 3 | 2 | 2 |
| bare_delimited: movie_fanatics | 2 | 2 | 2 |
| bare_delimited: vaker_media | 4 | 2 | 2 |
| bare_delimited: www.1tamilmv.art | 3 | 2 | 2 |
| bare_delimited: www_1tamilmv_live | 2 | 2 | 2 |
| bare_delimited: www_1tamilmv_pro | 6 | 2 | 2 |
| bare_delimited: www_1tamilmv_space | 2 | 2 | 2 |
