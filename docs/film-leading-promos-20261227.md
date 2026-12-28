# Leading promo follow-up — 27 December 2026

The completed full repair reported 134 applied moves. A subsequent **read-only** catalogue audit examined every title beginning with BM Links, CVM or Movies in the live FilmBot database. All 626 source identities and 771 indexed files were sampled (no query truncation).

| Source label | Identities | Files | Complete groups with verified targets | Files with verified targets |
|---|---:|---:|---:|---:|
| BM Links | 289 | 319 | 280 | 310 |
| CVM | 12 | 15 | 12 | 15 |
| Movies | 325 | 437 | 95 | 144 |
| Total | 626 | 771 | 387 | 469 |

These are bounded read-only replay results, not a persisted preview or applied moves. There were 470 complete, single-target candidate groups / 560 files before the destination check. The repair additionally holds any source group with incomplete, conflicting, undated, locked or unsupported evidence. Existing target identity/name/year, nonzero count, lock status, and up to 24 target video filenames were checked under the same policy as the bot; 302 source files remain outside the verified complete groups.

## Fixes

- Most BM Links records (318/319) carried captions; the common recovery-caption format is a literal filename wrapped in `[HM].`. Allow a fully identical filename caption with at most one such wrapper when the prefix itself has already been verified. This is not independent evidence; other captions still need the existing proof or remain held. Multiline or modified captions do not pass.
- Bare `CVM.` is allowed only with dated technical release evidence. Existing `@CVM_` behavior remains.
- Exact compound Movies uploader tags are added only where the sampled clean target also had independently corroborating dated video evidence. This covers the observed EE, Star, YT, CH, Hezz, Mall, HEVC, KFI, ZEE5 Official, Saina, Anylink, Malayalam, Jeevan, M4, Keerthy, MSD, Tamildub and other specifically named variants. Plain “Movies” and unknown handles are never added as global stopwords. Unsupported candidates (including KR and MDR forms without independently matching video destinations in this sample) are held for further review.
- For an undated source identity, a verified prefix and explicit release year in the filename may justify a move only to the existing dated video destination, with whole-group agreement. Never infer a year from the destination. Known source years cannot change under this rule.
- New `/filmrepair leading-promos` scope selects only these three leading title families and uses the normal exact preview/review/apply flow. `all` and `prefix-audit` share the same verified-prefix policy.

This change does not delete Telegram messages, change file references, write live catalogue records, or deploy the service. The user must run a fresh preview after a safe deployment and approve the exact token; do not reuse an earlier repair token.
