# Live FilmBot parser audit — 2026-12-26

Read-only audit run [51998433496](https://github.com/ilyvesta/filmbot/actions/runs/51998433496), against the deployed parser at b5afc3b796ad1b0ebb1ec2222ceda0a1c56d7673 and previous draft at 6a68d81288536024ec302196041b59c8a48f3864. Separate audit branch: film-current-parser-audit-20261226.

- 4,314 unique file observations, across 1,200 latest-created title identities (1,948 file observations), 1,200 suspect-prefix title identities (1,755 observations), and 1,000 random files. Cohorts overlap. Recent identity age range 0.33–197.99 hours; not a full census or a measure of arrival time for every file.
- 247 recent sampled files retained a prefix which the prior draft changes; 267 unique files across all cohorts. 402 files were unknown explicit-handle candidates; 101 families observed. This table covers the 30 returned families, each with independent dated target evidence for at least two identities (not proof for every file).
- A bounded check of 100 known-prefix source groups found 98 with complete current evidence (185 files); two lacked independent dated destination video evidence. No moves were performed. Future apply requires current preview and evidence validation.
- Separately: 145 other title differences, 28 draft year differences, 9 series-like filename observations, 10 nonmedia/unknown extensions and 2 unreadable titles. Review individually, not automatic repair; categories can overlap.

| Explicit handle | Candidate files | Identities | Independently corroborated identities |
|---|---:|---:|---:|
| @mw_linkz | 58 | 28 | 27 |
| @mv_pd | 51 | 25 | 25 |
| @cb_linkz | 25 | 10 | 10 |
| @hezz_movies | 23 | 11 | 8 |
| @mohlk_mg_ | 11 | 7 | 7 |
| @cb_links | 10 | 7 | 6 |
| @pm_old | 10 | 7 | 6 |
| @movie_collectionx | 7 | 6 | 5 |
| @cinema_villa | 7 | 5 | 4 |
| @c4_villa | 5 | 4 | 4 |
| @mmmoviemaniac_ | 4 | 4 | 4 |
| @cinema_petty | 8 | 4 | 3 |
| @mc_bollywood | 4 | 3 | 3 |
| @mc_linkzz | 3 | 3 | 3 |
| @telugupalaka_ht | 3 | 3 | 3 |
| @yt_movies | 5 | 3 | 3 |
| @gd_cs | 14 | 12 | 2 |
| @f_khj | 3 | 3 | 2 |
| @movie_fanatics | 4 | 3 | 2 |
| @tamilmv_live | 6 | 3 | 2 |
| @cinemagramz_new | 2 | 2 | 2 |
| @country_fellows | 3 | 2 | 2 |
| @el_chats | 3 | 2 | 2 |
| @fp_mg | 4 | 2 | 2 |
| @mm_all | 4 | 2 | 2 |
| @mt_new | 4 | 2 | 2 |
| @pf_hw | 3 | 2 | 2 |
| @pm_tamil | 3 | 2 | 2 |
| @swm_links | 2 | 2 | 2 |
| @uhd_moviess | 3 | 2 | 2 |

Patch: recognize 29 exact explicit handles only with an observed explicit separator and release cue, and allow underscore spacing around the existing MOHLK_MG pipe delimiter. No new bare-title stripping. Future prefix repair preview recognizes corresponding normalized title labels. All 41 local selected tests pass. The remaining 71 handle families were not added based on this report; recheck in a future read-only audit. No Telegram posts, Mongo catalogue writes or Cloudflare D1 writes. FilmBot recovery/indexing must be safely paused before any main merge or deployment; do not apply a stale repair preview.
