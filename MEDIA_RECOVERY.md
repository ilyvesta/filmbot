# Media preservation v2

The production deployment remains on main. These changes do not send any Telegram media, reparse existing identities, delete records, or automatically run a full backfill.

## Before starting
- Back up MongoDB and the existing recovery checkpoint.
- Make the current bot an administrator of the appropriate authorized storage channels.
- Never copy another bot's reusable ID into the current bot's delivery field. The file_unique_id is the exact identity key; the saved tg_file_id comes from the current authenticated bot.
- The audit pauses when the observed database data plus index size reaches 480 MB to reserve space on the 512 MB free tier. Storage metrics are approximate, not a guarantee that the quota cannot be reached.

## Film recovery channel
Append -1005637590725 to the existing FILE_CHANNELS value (keep other legitimate channels).
Set RECOVERY_CHANNELS=-1005637590725. This setting must be a subset of FILE_CHANNELS.
Redeploy from main. Test /index -1005637590725 1 50, verify an old exact UID points to a new channel/message and its film identity and count stay the same, then test a delivery. If successful, /index -1005637590725 1 processes the whole existing recovery channel and future posts are auto-indexed.
Only matching file_unique_id values can rebind an existing record. A recovered distinct UID is not discarded on size alone; it goes through the normal title parser, and uncertain titles can still be skipped for review.
The former location is retained in source_before_recovery. A replay of an older message in the same recovery channel cannot move the reference backwards.
Missing/mismatched variants without a saved ID are omitted from normal variant selection. A cached ID is not proof of availability; the bot may attempt delivery. Search title counts remain catalogue counts, not live verified availability. 

## Admin commands (private bot chat)
- /mediaaudit status : total indexed records, saved reusable IDs, last source observation, unknown records and checkpoint per channel.
- /mediaaudit CHANNEL 1 200 : bounded first test, existing indexed references only.
- /mediaaudit CHANNEL 1 : full audit/backfill from the beginning to the maximum indexed message ID observed at start.
- /mediaaudit CHANNEL : resume from the last durable checkpoint.
- /mediaaudit stop : stop at a safe batch boundary; FloodWait is respected.

A missing reply or inaccessible channel is not proof that media was deleted. The audit only records missing when Telegram explicitly returns an empty message for the requested ID. A source last verified is historical evidence and may subsequently disappear. Neither source checks nor saved IDs guarantee a successful send. Audit writes only observation fields and eligible IDs. It never sends media or deletes a record. It does not auto-restart after a process restart; resume with the same command.

## Compare old export without sending files
On the recovery host, run the read-only comparison utility with the old export and a current read-only MongoDB credential:
```sh
python tools/compare_recovery_catalogue.py /home/ubuntu/telegram-recovery/film_old.db
```
The program prompts privately for the current FilmBot URI unless FILM_MONGO_URI is already set. It prints aggregate counts only and does not alter either database or the recovery progress. Do not skip transfers solely because a matching record exists; the old export needs to be compared with fresh source observations. No automatic transfer-skipping is enabled.

