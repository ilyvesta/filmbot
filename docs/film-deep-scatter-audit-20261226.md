# Deep scatter FilmBot audit — 2026-12-26

[Read-only audit run 52003664698](https://github.com/ilyvesta/filmbot/actions/runs/52003664698) on separate branch film-deep-scatter-audit-20261226, reviewed against deployed parser b5afc3b796ad1b0ebb1ec2222ceda0a1c56d7673 and draft 4c3b3fa0fa281c7db5235e41f97f1ac31224b826.

- 9,224 unique file observations, 6,877 sampled/represented identities. 128 independently offset ID ranges with 20 titles each (hashed IDs, not chronological); 8 timestamp windows, eight release-year bands including unknown, upper/lower header ranges, 2,600 randomly selected files from 3 represented source channels (804 with captions). Small groups sampled opposite file ID ends. Cohorts overlap; no full census or claim of zero overlap with previous audits.
- 339 unique file observations where deployed parsing matches stored polluted identity but pending draft changes it. 635 known-prefix differences, 300 unrecognised-prefix candidate observations, 250 potentially overlapping candidate forms; 32 forms reached at least two distinct independently corroborated canonical target IDs. 72 selected complete-group checks, 38 groups/48 files with complete current evidence. No persisted preview or moves.
- Other observed differences: 206 title differences, 45 year differences, 126 explicit caption differences, 46 series-like files, 61 unknown/nonmedia extensions, 22 unreadable titles. Categories overlap; differences are not necessarily errors. Series indexing disabled in live settings. No generic year, caption, or series deletion policy changed.
- Separate read-only title prefix scan returned 100 top domain-like variants. Of 61 additional combinations with at least two affected-looking identities, 325 stored identities / 460 indexed files matched. Obtained actual sample files from 164 source identities (222 files). 205 file probes / 151 candidate target IDs; proof found 202 independently corroborated filename observations across 54 labels. 44 additional exact host/TLD combinations with at least two distinct clean dated target films: 252 stored identity matches / 370 indexed files by count (not individually confirmed). Other 17 combinations remain review-only.
- Added 44 exact encoded-domain pairs and 15 non-domain label/delimiter forms from the independently corroborated spread sample. No generic www stripping, arbitrary suffix guessing, generic language words, generic short acronym space-delimited stripping, or yearless guessing. Short bare acronyms require technical evidence; explicit handles require dated release evidence. Longer source labels retain priority. Prefix scan selector includes candidates, without authorizing moves.
- Replayed 250 actual sample filenames under live parser options: 189/189 domain and 60/61 non-domain matched expected title/year. 216 passed isolated file proof; 33 held by caption/extension/lock proof and one MW Urumi file lacking required technical evidence remains held. Full source group, independent target video and exact approval still required. 54 selected local tests passed (includes standalone deep audit tests).
- No Mongo catalogue or D1 writes, Telegram posts, or deployed code changes. Draft remains pending safe recovery pause.

## Domain pairs with independent target evidence

| Encoded domain label | Distinct canonical targets in targeted follow-up | File observations |
|---|---:|---:|
| www tamilblasters bid | 4 | 4 |
| www 7movierulz cc | 3 | 3 |
| www tamilblasters uk | 3 | 8 |
| www movcr st | 4 | 4 |
| www dvdwap com | 4 | 6 |
| www tamilblasters wf | 4 | 6 |
| www tamilmv io | 3 | 3 |
| www tamilblasters eu | 3 | 5 |
| www 1tamilmv mx | 3 | 6 |
| www 1tamilmv guru | 3 | 4 |
| www 1tamilmv golf | 3 | 5 |
| www tamilblasters re | 3 | 3 |
| www tamilrockers lv | 3 | 3 |
| www tamilblasters pl | 3 | 3 |
| www x265lk com | 3 | 3 |
| www malayalamdubbed ml | 3 | 4 |
| www tamilblasters ws | 3 | 3 |
| www 1tamilmv team | 2 | 2 |
| www tamilrockers to | 2 | 2 |
| www tamilblasters bz | 4 | 4 |
| www tamilrockers ws | 4 | 6 |
| www tamilblasters me | 5 | 8 |
| www tamilrockers com | 5 | 5 |
| www dvdwo site | 5 | 5 |
| www 1tamilmv us | 5 | 11 |
| www dvdwo pw | 5 | 5 |
| www 1tamilmv fun | 5 | 9 |
| www 1tamilmv bar | 5 | 10 |
| www tamilblasters one | 5 | 9 |
| www 1tamilmv sbs | 4 | 6 |
| www 4movierulz ag | 2 | 2 |
| www 7movierulz sh | 2 | 2 |
| www 1tamilmv fans | 2 | 3 |
| www movcr to | 2 | 2 |
| www tamilblasters top | 2 | 3 |
| www tamilblasters party | 2 | 2 |
| www htpmovies org | 2 | 4 |
| www tamilrockers at | 2 | 2 |
| www 1tamilmv cc | 2 | 4 |
| www 1tamilmv cloud | 2 | 2 |
| www 1tamilmv work | 2 | 2 |
| www 2movierulz gs | 2 | 2 |
| www 6movierulz com | 2 | 2 |
| www cpasbien com | 2 | 2 |

## Non-domain sample forms

| Candidate | Kind | Distinct independent target identities |
|---|---|---:|
| ob | at_underscore | 4 |
| gc | at_underscore | 3 |
| le_mas | at_explicit | 3 |
| dvdwo | bare_delimited | 3 |
| dvdworld | bare_delimited | 3 |
| fl | bare_delimited | 3 |
| mf | bare_delimited | 3 |
| tmw_ch | at_explicit | 2 |
| kande76 | at_underscore | 2 |
| cb | bare_delimited | 2 |
| mc | bare_delimited | 2 |
| moviesclub | bare_delimited | 2 |
| mw | bare_delimited | 2 |
| wml | bare_delimited | 2 |
| newrelease | named_dash | 2 |
