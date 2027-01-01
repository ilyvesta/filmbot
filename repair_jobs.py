"""A single, durable GitHub-to-FilmBot repair mailbox.

Only the live bot executes the existing repair command. No external catalogue
writer, no second parser, no automatic approval and no automatic takeover of a
running request. The ordinary journal remains the source of truth for recovery.
"""
from __future__ import annotations
import asyncio
import hashlib
import logging
import re
import time
from pathlib import Path
from html import unescape

log = logging.getLogger(__name__)
MAILBOX = "film-repair-workflow-v1"
TERMINAL = ("complete", "failed", "interrupted", "expired")
TOKEN = re.compile(r"[0-9a-f]{16}")
REQUEST = re.compile(r"[0-9a-f]{32}")
POLL_SECONDS = 15
QUEUE_TTL = 600
STALE_SECONDS = 300
SCOPES = ("all", "prefix-audit", "hurt-locker", "leading-promos", "promo-followup",
          "prominent-promos", "multipart-archives", "aliases", "timestamps", "promos", "targeted", "identity-evidence", "reviewed-catalogue")
ACTIONS = ("preview", "apply", "resume", "discard")

def engine_version():
    root = Path(__file__).parent
    h = hashlib.sha256()
    for name in ("repair_jobs.py","film_repair.py","parse.py","film_rules.py",
                 "film_identity.py","normalize.py","release_filename.py","multipart_release.py",
                 "targeted-movie-repairs.json","verified-movie-identities.json","catalogue-suppression.json","catalogue_visibility.py"):
        p = root/name
        h.update(name.encode() + b"\0" + (p.read_bytes() if p.exists() else b"missing") + b"\0")
    return h.hexdigest()

def validate_sources(sources):
    if not isinstance(sources,(list,tuple)) or not 1<=len(sources)<=500 or any(
            not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{10}",v) for v in sources):
        raise ValueError("Identity evidence requires 1–500 exact source IDs")
    if len(set(sources))!=len(sources):
        raise ValueError("Duplicate identity source IDs")
    return sorted(sources)

def validate(action, scope, token, sources=None):
    if action == "preview" and scope == "identity-evidence":
        validate_sources(sources)
    elif sources is not None and sources != []:
        raise ValueError("Source IDs are only accepted for identity-evidence preview")
    if action not in ACTIONS:
        raise ValueError("Unknown repair action")
    if action == "preview":
        if scope not in SCOPES or token:
            raise ValueError("Preview requires a known scope and no approval token")
    elif not TOKEN.fullmatch(token or ""):
        raise ValueError("Apply, resume and discard require the exact repair token")

def plan_identity(plan):
    return (plan.get("token"), plan.get("status")) if plan else (None,None)

def plan_summary(plan):
    if not plan:
        return None
    # Do not expose file IDs, message IDs, captions or connection details.
    return {k:plan[k] for k in ("token","scope","status","checked","files","skips",
            "proposed","applied","held","pos","group_count","pending","reasons") if k in plan}

def prepare_call(job, plan):
    action,scope,token = job["action"],job.get("scope",""),job.get("token","")
    validate(action,scope,token,job.get("sources"))
    status = (plan or {}).get("status")
    if action == "preview":
        if plan and (status not in ("complete","cancelled") or plan.get("pending")):
            raise ValueError("Existing repair plan; review, resume or explicitly discard it first")
        return [scope,*validate_sources(job.get("sources"))] if scope=="identity-evidence" else [scope]
    if not plan or plan.get("token") != token:
        raise ValueError("Repair token does not match the current plan")
    if action == "apply" and status == "preview" and plan.get("proposed",0)>0 and not plan.get("pending"):
        return ["apply",token]
    if action == "resume" and status in ("scanning","scan_paused","applying","paused"):
        return ["resume"]
    if action == "discard" and status in ("preview","scanning","scan_paused") and not plan.get("pending"):
        return ["discard"]
    raise ValueError("Requested action is incompatible with current repair state")

def success(action, before, after):
    if action == "discard":
        return after is None
    if not after:
        return False
    if action == "preview":
        return after.get("token") != (before or {}).get("token") and after.get("status")=="preview"
    if after.get("token") != (before or {}).get("token"):
        return False
    if action == "apply":
        return after.get("status")=="complete"
    return after.get("status") in ("preview","complete")

class Output:
    def __init__(self):
        self.text = ""
    async def say(self,text):
        await self.edit_text(text)
        return self
    async def edit_text(self,text,**_):
        self.text=unescape(re.sub(r"</?(?:b|code|i)>","",text))[:3500]

async def execute(ctx, client, job):
    from film_repair import command,state
    db=ctx.store.db
    request=job["request"]
    # The claim is atomic and never stolen; a cancelled/expired job cannot run.
    claim=await db.settings.update_one({"_id":MAILBOX,"request":request,
        "status":"queued","expires":{"$gt":int(time.time())}},
        {"$set":{"status":"running","started":int(time.time()),"heartbeat":int(time.time())}})
    if not claim.modified_count:
        return
    output=Output()
    async def heartbeat():
        while True:
            await asyncio.sleep(30)
            row=await db.settings.find_one({"_id":MAILBOX,"request":request,"status":"running"},
                                           {"stop_requested":1})
            if not row:
                if ctx.maintenance=="filmrepair":
                    ctx.filmrepair_stop=True
                return
            if row.get("stop_requested") and ctx.maintenance=="filmrepair":
                ctx.filmrepair_stop=True
            await db.settings.update_one({"_id":MAILBOX,"request":request,"status":"running"},
                {"$set":{"heartbeat":int(time.time())}})
    pulse=asyncio.create_task(heartbeat())
    result="failed"
    snapshot=None
    note=""
    try:
        if job.get("engine") != engine_version():
            raise ValueError("Deploy the matching repair engine before submitting this job")
        before=await state(db)
        args=prepare_call(job,before)
        # Even if an admin starts a repair between the reads, reject the stale
        # job in command() before it takes ownership of the shared plan.
        await command(ctx,client,args,output.say,expected_plan=plan_identity(before))
        after=await state(db)
        snapshot=plan_summary(after)
        result="complete" if success(job["action"],before,after) else "interrupted" if after and after.get("status") in ("paused","scan_paused","applying","scanning") else "failed"
        # Summary only, never include the Telegram messages/raw file metadata.
        note="Repair command finished" if result=="complete" else "Repair did not reach its requested terminal state; inspect plan status"
    except asyncio.CancelledError:
        result="interrupted";note="Bot stopped; inspect the persistent repair journal before resuming"
        raise
    except ValueError as e:
        note=str(e)
    except Exception:
        log.exception("Workflow repair failed")
        note="Repair failed; inspect bot logs and persistent plan"
    finally:
        pulse.cancel()
        await asyncio.gather(pulse,return_exceptions=True)
        try:
            await db.settings.update_one({"_id":MAILBOX,"request":request,"status":"running"},
                {"$set":{"status":result,"finished":int(time.time()),"note":note,"plan":snapshot}})
        except Exception:
            log.exception("Repair mailbox final status could not be stored; inspect journal")

async def worker(ctx,client):
    if not hasattr(ctx.store,"db"):
        return
    db=ctx.store.db
    while True:
        try:
            if ctx.ready and not ctx.maintenance and not ctx.index_job:
                job=await db.settings.find_one({"_id":MAILBOX,"status":"queued"})
                if job:
                    if job.get("expires",0)<=int(time.time()):
                        await db.settings.update_one({"_id":MAILBOX,"request":job["request"],"status":"queued"},
                            {"$set":{"status":"expired","note":"Job expired before the bot was available"}})
                    elif not (await ctx.store.settings()).get("index_job") and not ctx.maintenance and not ctx.index_job:
                        await execute(ctx,client,job)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Repair mailbox poll failed")
        await asyncio.sleep(POLL_SECONDS)
