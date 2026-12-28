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


async def find_admin_request(store, title):
    """Resolve a full request key or an unambiguous full displayed title."""
    from normalize import normalize
    title = title.strip()
    if not title:
        return []
    exact = await store.get_request(title)
    if exact:
        return [exact]
    norm = normalize(title)
    if not norm:
        return []
    found = []
    after = None
    while True:
        batch = await store.scan_open_requests(after, 100)
        for req in batch:
            if normalize(req["text"]) == norm:
                found.append(req)
                if len(found) >= 6:
                    return found
        if len(batch) < 100:
            return found
        after = batch[-1]["key"]


async def verify_requested_source(ctx, client, decision, budget, seen):
    """Check a few exact, otherwise eligible legacy references; never guess a title."""
    from dataclasses import replace
    from media_reference import media_id
    from request_availability import matches_file
    if (decision.state != "allow" or decision.spec.manual or len(decision.films) != 1
            or not callable(getattr(client, "get_messages", None))):
        return False
    if getattr(ctx, "maintenance", None) or getattr(ctx, "index_job", None):
        return False
    if time.monotonic() < getattr(ctx, "_request_probe_flood_until", 0):
        return False
    attempts = 0
    for rec in await ctx.store.film_files(decision.films[0].id):
        if budget[0] <= 0 or attempts >= 3:
            break
        if rec.uid in seen or rec.tg_file_id or rec.source_state is not None:
            continue
        if not rec.ch or not rec.mid or not matches_file(decision.spec, replace(rec, source_state="verified")):
            continue
        budget[0] -= 1
        attempts += 1
        seen[rec.uid] = time.monotonic() + 6 * 3600
        try:
            message = await client.get_messages(rec.ch, rec.mid)
            value = media_id(message, rec.uid)
            if not value:
                continue
            await ctx.store.remember_media_id(rec.uid, value)
            return True
        except FloodWait as exc:
            ctx._request_probe_flood_until = time.monotonic() + max(1, int(exc.value)) + 1
            break
        except Exception:
            log.debug("Request source could not be checked", exc_info=True)
    return False
