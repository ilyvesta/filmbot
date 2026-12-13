"""Admin-only, resumable source observation and reusable-ID backfill.
Read only Telegram metadata for existing catalogue rows. No sends, reparsing,
inserts, deletions, identity merges or file-count changes.
"""
from __future__ import annotations
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from media_reference import media_id

log=logging.getLogger(__name__)
BLOCK=200
CHECKPOINT_BLOCKS=10
# Leave headroom for normal catalogue writes on the Atlas free tier.
MAX_DB_MB=480

def observe(row,message,channel_key,mid_key):
    """A missing response is unknown. Only an explicit empty message is missing."""
    if message is None or getattr(message,"id",None)!=row[mid_key]:return None
    if getattr(message,"empty",False):return {"source_state":"missing"}
    if getattr(getattr(message,"chat",None),"id",None)!=row[channel_key]:return None
    media=getattr(message,"document",None) or getattr(message,"video",None) or getattr(message,"audio",None)
    if getattr(media,"file_unique_id",None)!=row["_id"]:return {"source_state":"mismatch"}
    value=media_id(message,row["_id"])
    return {"source_state":"verified", **({"tg_file_id":value} if value else {})}

def target(ctx):
    cat=getattr(ctx,"series_catalog",None)
    if cat is not None:
        from multidb import FederatedCollection
        cols=cat.files.parts() if isinstance(cat.files,FederatedCollection) else [cat.files]
        return cols,"channel","message_id","sid",cat
    return [ctx.store.db.files],"c","m","f",None

@asynccontextmanager
async def write_lock(ctx,cat):
    if cat is not None:
        async with cat._catalogue_write("media.backfill"):yield
    else:
        async with ctx.catalogue_lock:yield

async def check_capacity(cols):
    for col in cols:
        stats=await col.database.command("dbStats")
        mb=(stats.get("dataSize",0)+stats.get("indexSize",0))/1e6
        if mb>=MAX_DB_MB:
            raise RuntimeError("Database is near its storage quota; backfill paused to protect normal indexing.")

async def fetch(client,ch,ids,ctx):
    from pyrogram.errors import FloodWait
    while not ctx.media_audit_stop:
        try:
            return await client.get_messages(ch,ids)
        except FloodWait as exc:
            remaining=max(1,int(exc.value)+1)
            while remaining and not ctx.media_audit_stop:
                delay=min(remaining,10);await asyncio.sleep(delay);remaining-=delay
    return None

async def report_status(ctx,say):
    cols,ck,mk,fk,cat=target(ctx)
    keys={"records":{},"verified":{"source_state":"verified"},
          "missing":{"source_state":"missing"},"mismatch":{"source_state":"mismatch"},
          "saved_ids":{"tg_file_id":{"$type":"string","$ne":""}},
          "broken_without_id":{"source_state":{"$in":["missing","mismatch"]},"$or":[{"tg_file_id":{"$exists":False}},{"tg_file_id":None},{"tg_file_id":""}]}}
    counts={k:0 for k in keys}
    for col in cols:
        for k,q in keys.items():counts[k]+=await col.count_documents(q)
    counts["unverified"]=counts["records"]-counts["verified"]-counts["missing"]-counts["mismatch"]
    settings=await ctx.store.settings()
    lines=["<b>Media preservation status</b>","Indexed records: {:,}".format(counts["records"]),
           "Saved reusable IDs: {:,}".format(counts["saved_ids"]),
           "Source last verified: {:,}".format(counts["verified"]),
           "Source last missing: {:,}".format(counts["missing"]),
           "Source identity mismatch: {:,}".format(counts["mismatch"]),
           "Missing/mismatched without saved ID: {:,}".format(counts["broken_without_id"]),
           "Not checked: {:,}".format(max(0,counts["unverified"])),
           "Observations are not a guarantee of present delivery."]
    for ch in sorted(ctx.cfg.file_channels):
        pos=settings.get(f"media_cp_{ch}")
        if pos:lines.append(f"{ch}: next message {pos:,}")
    await say("\n".join(lines))

async def run(ctx,client,status,ch,start,end):
    from pymongo import UpdateOne
    cols,ck,mk,fk,cat=target(ctx)
    counts={"verified":0,"missing":0,"mismatch":0,"unknown":0,"saved":0}
    pos=start; blocks=0;last_report=0
    key=f"media_cp_{ch}"
    try:
        # Check actual channel visibility before inferring anything from empty messages.
        chat=await client.get_chat(ch)
        if int(chat.id)!=ch:raise RuntimeError("Unexpected channel identity.")
        member=await client.get_chat_member(ch,"me")
        role=getattr(member.status,"value",member.status)
        if role not in ("administrator","owner"):raise RuntimeError("Bot must be an administrator in the storage channel.")
        await check_capacity(cols)
        while pos<=end and not ctx.media_audit_stop:
            if getattr(ctx,"maintenance",None) or getattr(ctx,"index_job",None):
                raise RuntimeError("Other catalogue maintenance is active; audit paused.")
            hi=min(pos+BLOCK-1,end)
            groups=[]
            for col in cols:
                rows=[r async for r in col.find({ck:ch,mk:{"$gte":pos,"$lte":hi}},
                      {"_id":1,ck:1,mk:1,fk:1,"tg_file_id":1,"source_state":1}).limit(2001)]
                if len(rows)>2000:raise RuntimeError("Unexpected duplicate source density; audit paused.")
                groups.append((col,rows))
            ids=sorted({r[mk] for _,rows in groups for r in rows})
            if ids:
                messages=await fetch(client,ch,ids,ctx)
                if messages is None:break
                if not isinstance(messages,list):messages=[messages]
                by_mid={m.id:m for m in messages if m and getattr(m,"id",None) in ids}
                dirty=set()
                async with write_lock(ctx,cat):
                    for col,rows in groups:
                        ops=[]
                        for row in rows:
                            values=observe(row,by_mid.get(row[mk]),ck,mk)
                            if values is None:
                                counts["unknown"]+=1;continue
                            counts[values["source_state"]]+=1
                            if values.get("tg_file_id"):counts["saved"]+=1
                            values={k:v for k,v in values.items() if row.get(k)!=v}
                            if values:
                                ops.append(UpdateOne({"_id":row["_id"],ck:ch,mk:row[mk]},{"$set":values}))
                                if row.get(fk):dirty.add(row[fk])
                        if ops:await col.bulk_write(ops,ordered=False)
                if cat is not None:
                    for fid in dirty:cat._invalidate_show(fid)
                else:
                    for fid in dirty:ctx.variant_cache.invalidate(fid)
            pos=hi+1;blocks+=1
            if blocks%CHECKPOINT_BLOCKS==0:
                await ctx.store.set_setting(key,pos)
                await check_capacity(cols)
            if time.monotonic()-last_report>=15:
                last_report=time.monotonic()
                try:await status.edit_text(f"Media audit {ch}: next {pos:,} of {end:,}\n"+", ".join(f"{k}: {v:,}" for k,v in counts.items()))
                except Exception:pass
            await asyncio.sleep(0.6)
        await ctx.store.set_setting(key,pos)
        try:await status.edit_text(f"Media audit {'stopped' if pos<=end else 'complete'}; next message {pos:,}\n"+", ".join(f"{k}: {v:,}" for k,v in counts.items())+"\nNo files or identities deleted.")
        except Exception:pass
    except Exception as exc:
        log.exception("Media audit paused; last completed range retained")
        try:
            await ctx.store.set_setting(key,pos)
            await status.edit_text(f"Media audit paused at message {pos:,}. Check bot logs and retry /mediaaudit {ch}. No files were deleted.")
        except Exception:pass
    finally:
        ctx.media_audit_task=None

async def command(ctx,client,args,say):
    if not getattr(ctx,"ready",False):
        await say("Wait until the catalogue is loaded.");return
    if not args or args==["status"]:
        await report_status(ctx,say);return
    if args==["stop"]:
        ctx.media_audit_stop=True
        await say("Audit will stop at a safe batch boundary. Checkpoint retained.");return
    if getattr(ctx,"media_audit_task",None):
        await say("A media audit is active. /mediaaudit stop to pause it.");return
    if getattr(ctx,"maintenance",None) or getattr(ctx,"index_job",None):
        await say("Pause other catalogue maintenance before starting an audit.");return
    if len(args)>3:
        await say("Usage: /mediaaudit CHANNEL [START [END]]");return
    try:
        ch=int(args[0])
        if ch not in ctx.cfg.file_channels:raise ValueError()
        cols,ck,mk,_,_=target(ctx)
        bounds=[await col.find_one({ck:ch},{mk:1},sort=[(mk,-1)]) for col in cols]
        maximum=max((int(r[mk]) for r in bounds if r),default=0)
        if not maximum:
            await say("No indexed records reference this channel.");return
        settings=await ctx.store.settings()
        start=int(args[1]) if len(args)>1 else int(settings.get(f"media_cp_{ch}") or 1)
        end=min(maximum,int(args[2])) if len(args)>2 else maximum
        if start<1 or end<start:
            await say("No indexed message IDs in that range. Specify a start to repeat a completed audit.");return
    except (ValueError,TypeError):
        await say("Usage: /mediaaudit CHANNEL [START [END]] (configured storage channel only)");return
    status=await say(f"Media audit: {ch}, messages {start:,} to {end:,}. No reparse or deletion.")
    ctx.media_audit_stop=False
    ctx.media_audit_task=asyncio.create_task(run(ctx,client,status,ch,start,end))
