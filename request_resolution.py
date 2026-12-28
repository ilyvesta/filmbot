"""Close resolved requests independently of Telegram notification delivery."""
import asyncio
import logging
import time

from pyrogram.errors import FloodWait
from pyrogram.enums import ParseMode
from ui import Btn

log = logging.getLogger(__name__)
# Only known permanent delivery errors are terminal. Transient errors retry.
PERMANENT = {"UserIsBlocked", "UserDeactivated", "UserDeactivatedBan",
             "PeerIdInvalid", "ChatWriteForbidden", "InputUserDeactivated"}


def notice_buttons(rows):
    return [[{"text":b.text,"url":b.url} for b in row if b.url] for row in rows if any(b.url for b in row)]


def invalid_request(text):
    # Do not treat an unfamiliar title, unusual language or spelling as spam.
    return not any(c.isalnum() for c in str(text or ""))


async def deliver_resolution_notices(ctx, client, cap=60):
    from handlers import kb
    now = time.monotonic()
    if getattr(ctx,"_request_flood_until",0)>now:return
    backoff={k:v for k,v in getattr(ctx,"_request_notice_backoff",{}).items() if v>now}
    ctx._request_notice_backoff=backoff
    attempts=0
    for req in await ctx.store.pending_request_notices():
        remaining=set(req["users"])-set(req["notified"])-set(req["failed"])
        rows=[[Btn(b["text"],url=b["url"]) for b in row] for row in req["buttons"]]
        for uid in sorted(remaining):
            retry=(req["key"],req["ts"],uid)
            if backoff.get(retry,0)>now:continue
            if attempts>=cap:return
            live=await ctx.store.get_request(req["key"])
            if not live or live["open"] or live.get("ts")!=req["ts"] or uid not in live["users"] or uid in live.get("notified",[]):
                continue
            attempts+=1
            try:
                await client.send_message(uid,req["body"],parse_mode=ParseMode.HTML,reply_markup=kb(rows))
            except FloodWait as exc:
                ctx._request_flood_until=time.monotonic()+max(1,int(exc.value))+1
                return
            except Exception as exc:
                if type(exc).__name__ in PERMANENT:
                    await ctx.store.record_resolution_notice(req,uid,failed=True)
                else:
                    backoff[retry]=now+6*3600
                continue
            await ctx.store.record_resolution_notice(req,uid)
            await asyncio.sleep(.05)
        await ctx.store.finish_resolution_notices(req)
