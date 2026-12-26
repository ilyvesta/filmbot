# Hurt Locker follow-up — 2026-12-26

Read-only MongoDB queries found five identities / 38 records:
- canonical The Hurt Locker (2008): 33
- Infotainment The Hurt Locker (2008): 1
- GC The Hurt Locker (2008): 1
- Film pok The Hurt Locker (2008): 1
- | The Hurt Locker (2009): 2

The 2008 destination has existing independently parsed dated video evidence. AFI Movie Club identifies the film as 2008 (https://www.afi.com/news/the-hurt-locker-afi-movie-club/); AFI Catalog lists its 2009 US release (https://catalog.afi.com/Film/55793-THE-HURTLOCKER). Keep 2008 as catalogue canonical, and route only the exact reviewed title/year pair, only to a populated matching destination. No arbitrary adjacent-year merges. Existing manual locks and retirement mappings win.

Broader findings: 129 GC-prefix title results (18 sampled; 16 distinct dated source identities / 44 video filename observations corroborated by existing independently parsed dated target video); eight Infotainment-prefix rows (seven dated identities / ten file observations corroborated); Film_pok one observed dated identity with matching caption and existing target. New parser guards use only the distinctive observed filename delimiters and dated release evidence; GC also needs technical evidence. Generic bare labels, uncertain yearless files, and conflicting captions are not broadly stripped.

All five misplaced files in the read snapshot passed the updated repair proof function using the live parser settings; the current source group counts (1, 1, 1, 2) matched the file counts. This is NOT a persisted repair preview or an applied move. The narrow command `/filmrepair hurt-locker` will scan only the four reviewed source IDs, using the existing full-group proof, snapshot fingerprints, independent video destination checks, locks, token approval, journal and retire/redirect guard. Regenerate after deployment when recovery can safely pause; re-check source/target evidence during preview/apply. No changes made to MongoDB, D1, Telegram or deployed code. 43 selected local tests pass.
