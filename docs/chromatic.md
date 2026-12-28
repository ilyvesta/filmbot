# filtr (working title)

Three daily film colour challenges, each with a single continuous time-ordered barcode and four shuffled choices. Correct answers award 100 points; wrong answers and passes consume one round. Lagos midnight starts a new day. Play streak counts consecutive days with a completed round (including passes); win streak counts consecutive correct rounds and ends on a wrong answer, pass, or skipped day. Existing first-round records retain their keys and points.

## Commands
- /play — play or resume today's three rounds.
- /play_on, /play_off — opt into or stop daily reminders.
- /play_top — weekly leaderboard; anonymous player aliases.
- /playadmin on | off | private | public | time 19 — administrator controls; /playadmin shows status.
- Legacy /chromatic commands still work.

Keep CINECHROMA_API_KEY in Render. Legacy CHROMATIC_* settings are fallback defaults until overridden using /playadmin. Private pilot remains private until explicitly changed. The global command menu refreshes at restart; public invitations and commands work without a restart. Reminders are opt-in and a daily atomic claim avoids duplicate sends.

## Provider and storage
Cinechroma API terms require linked attribution wherever colour data are displayed: https://cinechroma.app/developers/terms. The game shows a minimal homepage attribution, never the film-specific source URL. Data remain private; no raw data is logged, committed or published. Free game, no donor perks. Confirm provider permission before commercial use.

Existing Mongo cache, days, players and attempts collections remain in use. A unique player+round ID prevents scoring twice. Cache refresh remains weekly. No Exivum or Cloudflare writes.

## Engagement
FilmBot records up to 14 distinct usage dates inside the previously existing once-daily user update. Earlier users retain their last known activity date; earlier unknown dates are not invented. Survey invitation on day 3, game invitation on day 14 (only public, enabled game); next private interaction, once each, never both on the same day. Existing survey respondents and known players are not invited to repeat. No bulk sends and no auto subscription. Survey is optional.
