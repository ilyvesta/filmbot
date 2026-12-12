# Vesta deployment and data preservation

Deploy the tested release on the existing default branch (main) using the existing Koyeb service and secrets. No deployment branch change or GitHub Telegram bot token is required.

GitHub refreshes only the small TMDB schedule cache twice daily. Scheduled refreshes run from main and may be disabled by setting the corresponding VESTA_*_SCHEDULE_ENABLED repository variable to false. All public Digest sends and private briefings are performed by the connected, ready bot runtime. Do not send announcements from GitHub when the bot is offline.

After deployment, verify /health, private and group search, media navigation, and the Digest preview. The 1 PM Lagos deadline follows the configured publication switch. Check that the first actual publication is successful.

## Media preservation
- A missing source message must never trigger catalogue removal.
- New accessible, unprotected media can store its reusable Telegram file_id; legacy rows can gain one when the exact source is encountered again. file_unique_id is an identity key, not a resend credential.
- A reusable ID can still become invalid. It is not a backup of the actual bytes. Keep separately authorized backups of your media and database.
- Source channel messages are excluded from the automatic expiry sweeper.
- Do not run a bulk purge or re-index with delete semantics to address missing source messages. Audit first; recover from an authorized original or backup.
- No automatic recovery can be guaranteed for old source posts already gone and never recorded with a usable file_id.

Rollback: pause publication in the bot, restore the previous tested runtime only if necessary, and preserve the database and claims. Do not clear recovery references or run catalogue deletion tasks.
