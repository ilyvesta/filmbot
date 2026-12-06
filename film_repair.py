"""Bounded, reviewed FilmBot catalogue corrections. MongoDB only.

A preview stores an exact list of proposed actions and source fingerprints.
Apply/resume serializes writes with the existing catalogue lock. Every file
move is journaled before the write and counts are recomputed, not incremented.
No Telegram media is deleted, and no same-size deduplication is performed.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from html import escape
from normalize import normalize
from index import film_id
from parse import (_AUDITED_HANDLE, _TECH_TITLE, parse_filename, parse_best,
                   strip_custom_promos, is_junk, VIDEO_EXTS, SUB_EXTS, caption_evidence)
from store import FileRec, _doc
from film_identity import read_manifest, source_digest, verified_source, MAX_SOURCE_FILES

log = logging.getLogger(__name__)
STATE = "film-v6-repair"
REDIRECT_PREFIX = "film-v6-retired:"
MAX_ACTIONS = 5000
MAX_GROUPS = 10000
SUSPICIOUS = r"^(?:@|[\s_]+@|\d{3,4}p(?:$| )|4k(?:$| )|x26[45](?:$| )|h26[45](?:$| )|hevc(?:$| )|web[- ]?dl(?:$| )|bluray(?:$| )|aac(?:$| ))"

def fingerprint(cfg, mappings):
    value = [cfg.get("custom_promos") or [], cfg.get("parser_rules") or {}, bool(cfg.get("index_series")), mappings]
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def same_identity(doc, title, year):
    return bool(doc and normalize(doc.get("t")) == normalize(title) and doc.get("y") == year)

def clean_known_title(title, promos):
    result = _AUDITED_HANDLE.sub("", title or "")
    return strip_custom_promos(result, promos)

def proposed_move(source, doc, cfg, mapping=None):
    """Only correct demonstrably polluted title identities or approved exact mappings."""
    promos = cfg.get("custom_promos") or []
    raw = doc.get("n","")
    p = parse_filename(raw, promos=promos, rules=cfg.get("parser_rules"))
    if p.kind == "series":
        return None, "series"
    if is_junk(p.title) or not normalize(p.title) or (p.ext or "").lower() not in VIDEO_EXTS | SUB_EXTS:
        return None, "unreadable_or_nonmedia"
    # Unknown leading handles can swallow title text. Never guess a destination.
    cleaned = clean_known_title(raw, promos)
    if re.match(r"^[\s_]*@", cleaned):
        return None, "unregistered_handle"
    # A plausible explicit conflicting caption must not be silently ignored.
    cap = caption_evidence(doc.get("cap"))
    if cap:
        first = re.sub(r"(?i)^(?:movie(?: name)?|film(?: name)?|title)\s*:\s*", "", cap.splitlines()[0])
        other = parse_filename(first, promos=promos, rules=cfg.get("parser_rules"))
        if (other.year and not is_junk(other.title)
                and (normalize(other.title) != normalize(p.title) or p.year and other.year != p.year)):
            return None, "caption_conflict"
    if mapping:
        if normalize(p.title) != normalize(mapping["title"]) or p.year != mapping["year"]:
            return None, "mapping_evidence_changed"
        title, year = mapping["title"], mapping["year"]
    else:
        old_title, old_year = source.get("t",""), source.get("y")
        stripped = clean_known_title(old_title, promos)
        promo = stripped != old_title and normalize(stripped) == normalize(p.title)
        technical = bool(_TECH_TITLE.fullmatch(old_title.strip()))
        if not (promo or technical):
            return None, "unproven_title_change"
        if technical and p.year is None:
            return None, "technical_title_without_year"
        if old_year is not None and p.year != old_year:
            return None, "year_conflict"
        title, year = p.title, p.year
    target = film_id(normalize(title), year)
    if target == source["_id"]:
        return None, "same_identity"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":target,
            "title":title,"year":year}, None

def redirect_destination(source, files, actions, mapping, promos):
    # Only redirect a complete, single, demonstrably same-title identity.
    if not files or len(files) != len(actions) or len({x["target"] for x in actions}) != 1:
        return None
    a = actions[0]
    if mapping:
        return a["target"] if a["target"] == mapping["target"] else None
    stripped = clean_known_title(source.get("t",""),promos)
    if (stripped != source.get("t") and normalize(stripped) == normalize(a["title"])
            and source.get("y") == a["year"]):
        return a["target"]
    return None

async def load_redirects(ctx):
    if not hasattr(ctx.store,"db"):
        return
    rows = {}
    async for d in ctx.store.db.settings.find({"_id":{"$regex":"^"+REDIRECT_PREFIX},"target":{"$type":"string"}},
                                              {"target":1}).limit(MAX_GROUPS+1):
        a,b=d["_id"][len(REDIRECT_PREFIX):],d["target"]
        if re.fullmatch(r"[0-9a-f]{10}",a) and re.fullmatch(r"[0-9a-f]{10}",b) and a!=b:
            rows[a]=b
    if len(rows)>MAX_GROUPS:
        raise ValueError("Too many FilmBot redirects; review before startup")
    ctx.index.load_redirects(rows)
    pending=await ctx.store.db.settings.find_one({"_id":STATE},{"status":1})
    ctx.filmrepair_preserve=bool(pending and pending.get("status") in ("applying","paused"))

async def save(db, plan):
    await db.settings.replace_one({"_id":STATE},{"_id":STATE,**plan},upsert=True)

async def checkpoint(db, plan):
    fields = ("status","pos","item","started","pending","group_applied","applied","held")
    r = await db.settings.update_one({"_id":STATE,"token":plan["token"]},
                                      {"$set":{k:plan[k] for k in fields}})
    if r.matched_count != 1:
        raise RuntimeError("Film repair checkpoint changed")

async def state(db):
    d = await db.settings.find_one({"_id":STATE})
    if d:
        d.pop("_id",None)
    return d

async def target_valid(db, a, *, require_existing=False):
    d = await db.films.find_one({"_id":a["target"]})
    if not d:
        return not require_existing
    return not d.get("locked") and same_identity(d,a["title"],a["year"])

async def sync_count(ctx, fid):
    """Exact recount makes retry after any interrupted write idempotent."""
    db=ctx.store.db
    n=await db.files.count_documents({"f":fid})
    d=await db.films.find_one({"_id":fid})
    if not d:
        if n:
            raise RuntimeError("Missing destination film; repair journal retained")
        ctx.index.remove_film(fid)
        ctx.variant_cache.invalidate(fid)
        return
    await db.films.update_one({"_id":fid},{"$set":{"n":n}})
    await asyncio.to_thread(ctx.index.refresh_film,fid,d["t"],d.get("y"),n,d.get("h",0),d.get("a",[]))
    ctx.variant_cache.invalidate(fid)

async def ensure_target(db, a, ts):
    await db.films.update_one({"_id":a["target"]},{"$setOnInsert":{
        "t":a["title"],"y":a["year"],"n":0,"h":0,"a":[],"ts":ts or int(time.time())}},upsert=True)
    if not await target_valid(db,a,require_existing=True):
        raise RuntimeError("Destination changed or locked")

async def skip_action(ctx, client, d, cfg):
    """Inspect only promising retained unreadable records; fetch metadata, never video."""
    from handlers import _media_of
    promos=cfg.get("custom_promos") or []
    preliminary=parse_filename(d.get("n",""),promos=promos,rules=cfg.get("parser_rules"))
    if is_junk(preliminary.title) or preliminary.kind=="series" or preliminary.year is None:
        return None
    try:
        msg=await asyncio.wait_for(client.get_messages(d["c"],d["m"]),timeout=20)
    except Exception:
        return None
    if not msg or getattr(msg,"empty",False):
        return None
    media,ext=_media_of(msg)
    if not media or media.file_unique_id!=d["_id"] or msg.chat.id!=d["c"] or msg.id!=d["m"]:
        return None
    raw=getattr(media,"file_name",None) or ""
    p=parse_best(raw,getattr(msg,"caption",None),promos=promos,rules=cfg.get("parser_rules"))
    explicit=parse_filename(raw,promos=promos,rules=cfg.get("parser_rules"))
    if (p.kind!="movie" or explicit.kind!="movie" or is_junk(p.title) or not normalize(p.title)
            or not explicit.year or p.year!=explicit.year or normalize(p.title)!=normalize(explicit.title)
            or (p.ext or ext or "").lower() not in VIDEO_EXTS|SUB_EXTS
            or re.match(r"^[\s_]*@",clean_known_title(raw,promos))):
        return None
    fid=film_id(normalize(p.title),p.year)
    rec=FileRec(d["_id"],fid,d["c"],d["m"],media.file_size or d.get("z",0),p.resolution,
                p.source,p.languages,raw[:255],p.codec,p.group,p.tags,p.ext or ext,
                caption_evidence(getattr(msg,"caption",None)))
    a={"uid":d["_id"],"target":fid,"title":p.title,"year":p.year,"doc":_doc(rec),
       "skip":{"_id":d["_id"],"k":"unreadable","n":d.get("n"),"c":d["c"],"m":d["m"],"t":d.get("t")}}
    if not await target_valid(ctx.store.db,a) or await ctx.store.get_file(rec.uid) or await ctx.store.existing_lookalike(rec):
        return None
    return a

async def preview(ctx,client,cfg,mappings,status):
    db=ctx.store.db
    from handlers import _edit
    criteria={"$or":[{"t":{"$regex":SUSPICIOUS,"$options":"i"}},{"_id":{"$in":list(mappings)}}]}
    groups=[]; held={}; actions=0; checked=0; total_files=0
    def hold(reason,n=1):
        held[reason]=held.get(reason,0)+n
    async for source in db.films.find(criteria).sort("_id",1).limit(MAX_GROUPS+1):
        if getattr(ctx,"filmrepair_stop",False):
            return None
        checked+=1
        if checked>MAX_GROUPS:
            hold("group_limit"); break
        if source.get("locked"):
            hold("locked",max(1,source.get("n",1))); continue
        files=[d async for d in db.files.find({"f":source["_id"]}).sort("_id",1).limit(MAX_SOURCE_FILES+1)]
        total_files+=len(files)
        if not files or len(files)>MAX_SOURCE_FILES or len(files)!=source.get("n"):
            hold("count_changed_or_group_limit"); continue
        mapping=mappings.get(source["_id"])
        if mapping:
            target=await db.films.find_one({"_id":mapping["target"]})
            target_files=[d async for d in db.files.find({"f":mapping["target"]}).limit(MAX_SOURCE_FILES)]
            if not verified_source(mapping,source,target,files,target_files,cfg.get("custom_promos") or []):
                hold("manifest_evidence_changed",len(files)); continue
        found=[]
        for d in files:
            a,reason=proposed_move(source,d,cfg,mapping)
            if not a:
                hold(reason); continue
            if not await target_valid(db,a,require_existing=bool(mapping)):
                hold("target_conflict"); continue
            found.append(a)
        if found:
            if actions+len(found)>MAX_ACTIONS:
                hold("action_limit"); break
            groups.append({"source":{"_id":source["_id"],"t":source["t"],"y":source.get("y")},
                           "digest":source_digest(files),"actions":found,
                           "redirect":redirect_destination(source,files,found,mapping,cfg.get("custom_promos") or []),
                           "all_files":len(found)==len(files)})
            actions+=len(found)
        if checked%50==0:
            await _edit(status,f"Film repair preview: {checked:,} identities · {actions:,} proposed files",None)
    # Recheck only unreadable skips; never revive look-alikes or intentional series skips.
    skips=0
    async for d in db.skips.find({"k":"unreadable"}).sort("_id",1).limit(1000):
        if getattr(ctx,"filmrepair_stop",False):
            return None
        if actions>=MAX_ACTIONS:
            hold("action_limit"); break
        skips+=1
        a=await skip_action(ctx,client,d,cfg)
        if a:
            groups.append({"source":None,"actions":[a]})
            actions+=1
        else:
            hold("skip_unresolved")
        if skips%50==0:
            await _edit(status,f"Film repair preview: {checked:,} identities · {skips:,} skips · {actions:,} proposed files",None)
    return {"token":secrets.token_hex(4),"status":"preview","config":fingerprint(cfg,mappings),
            "groups":groups,"pos":0,"item":0,"started":False,"pending":False,
            "group_applied":0,"applied":0,"held":0,"checked":checked,"files":total_files,"skips":skips,
            "proposed":actions,"reasons":held}

async def apply_move(ctx,group,a,pending):
    db=ctx.store.db; s=group["source"]; source=s["_id"]
    current=await db.files.find_one({"_id":a["uid"]})
    # Recover after the write but before recount/checkpoint. Never repeat increments.
    if pending and current and current.get("f")==a["target"] and source_digest([current])==a["digest"]:
        await sync_count(ctx,a["target"]); await sync_count(ctx,source); return True
    live=await db.films.find_one({"_id":source})
    if (not current or current.get("f")!=source or source_digest([current])!=a["digest"]
            or not same_identity(live,s["t"],s.get("y")) or live.get("locked")
            or not await target_valid(db,a)):
        if pending:
            await sync_count(ctx,source)
            await sync_count(ctx,a["target"])
        return False
    await ensure_target(db,a,live.get("ts"))
    r=await db.files.update_one({"_id":a["uid"],"f":source,"n":current.get("n"),
                                 "c":current.get("c"),"m":current.get("m"),"z":current.get("z"),
                                 "cap":current.get("cap"),"x":current.get("x")},
                                {"$set":{"f":a["target"]}})
    if r.matched_count!=1:
        raise RuntimeError("File changed during write; resume journal")
    await sync_count(ctx,a["target"]); await sync_count(ctx,source)
    return True

async def apply_skip(ctx,client,a,cfg,pending):
    db=ctx.store.db
    current=await db.files.find_one({"_id":a["uid"]})
    if pending and current and all(current.get(k)==v for k,v in a["doc"].items()):
        await sync_count(ctx,a["target"])
        await db.skips.delete_one(a["skip"])
        return True
    skip=await db.skips.find_one(a["skip"])
    if current or not skip or not await target_valid(db,a):
        return False
    fresh=await skip_action(ctx,client,skip,cfg)
    if fresh!=a:
        return False
    await ensure_target(db,a,None)
    await db.files.insert_one({"_id":a["uid"],**a["doc"]})
    await sync_count(ctx,a["target"])
    await db.skips.delete_one(a["skip"])
    return True

async def retire(ctx, group):
    """Archive emptied source metadata before deletion; redirect only unambiguous identities."""
    db=ctx.store.db; source=group["source"]["_id"]
    if await db.files.find_one({"f":source},{"_id":1}):
        return
    live=await db.films.find_one({"_id":source})
    archive_id=REDIRECT_PREFIX+source
    existing=await db.settings.find_one({"_id":archive_id})
    if live and (live.get("locked") or not same_identity(live,group["source"]["t"],group["source"].get("y"))):
        return
    if not live and not existing:
        return
    target=group.get("redirect")
    if target and not await db.files.find_one({"f":target},{"_id":1}):
        target=None
    if existing and existing.get("target") != target:
        # A revived identity may no longer represent the historical redirect.
        # Keep it hidden at count zero rather than rewrite an older link.
        return
    if live:
        await db.settings.update_one({"_id":archive_id},{"$setOnInsert":{"original":live,"target":target,
                                            "created":int(time.time())}},upsert=True)
        await db.films.delete_one({"_id":source,"locked":{"$ne":True},"n":0})
    if not await db.films.find_one({"_id":source},{"_id":1}):
        ctx.index.remove_film(source)
        archive=await db.settings.find_one({"_id":archive_id})
        if archive and archive.get("target"):
            ctx.index.add_redirect(source,archive["target"])
        ctx.variant_cache.invalidate(source)

def summary(plan):
    reasons=", ".join(f"{escape(k)}: {v:,}" for k,v in sorted(plan.get("reasons",{}).items()))
    lines=[f"<b>Film repair — {escape(plan['status'])}</b>",
           f"Identities checked {plan['checked']:,} · files sampled {plan['files']:,} · skips checked {plan['skips']:,}",
           f"Proposed {plan['proposed']:,} · applied {plan['applied']:,} · held on apply {plan['held']:,}",
           f"Groups {plan['pos']:,}/{len(plan['groups']):,} · pending write: {'yes' if plan['pending'] else 'no'}"]
    if reasons: lines.append("Preview held: "+reasons[:1000])
    if plan["status"]=="preview":
        for group in plan["groups"][:6]:
            a=group["actions"][0]; before=group["source"]["t"] if group["source"] else "Unreadable skip"
            lines.append(f"{escape(before[:60])} → {escape(a['title'][:60])} ({a['year'] or '-'}) · {len(group['actions'])} files")
        if plan["proposed"]: lines.append(f"Approve exact preview: <code>/filmrepair apply {plan['token']}</code>")
        lines.append("Review exact proposed moves: /filmrepair review 1 · /filmrepair discard")
        lines.append("No catalogue writes during preview.")
    elif plan["status"] in ("applying","paused"):
        lines.append("/filmrepair stop · /filmrepair resume · /filmrepair cancel (after safe stop)")
    return "\n".join(lines)

async def run_apply(ctx,client,plan,cfg,status):
    from handlers import _edit
    db=ctx.store.db
    while plan["pos"]<len(plan["groups"]):
        if getattr(ctx,"filmrepair_stop",False):
            plan["status"]="paused"; await checkpoint(db,plan); return
        group=plan["groups"][plan["pos"]]
        async with ctx.catalogue_lock:
            if not plan["started"]:
                if group["source"]:
                    s=group["source"]
                    live=await db.films.find_one({"_id":s["_id"]})
                    rows=[d async for d in db.files.find({"f":s["_id"]}).limit(MAX_SOURCE_FILES+1)]
                    if (not same_identity(live,s["t"],s.get("y")) or live.get("locked")
                            or len(rows)>MAX_SOURCE_FILES or source_digest(rows)!=group["digest"]):
                        plan["held"]+=len(group["actions"]); plan["pos"]+=1; await checkpoint(db,plan); continue
                plan["started"]=True; await checkpoint(db,plan)
            if plan["item"]<len(group["actions"]):
                a=group["actions"][plan["item"]]; was_pending=plan["pending"]
                plan["pending"]=True; await checkpoint(db,plan)
                ok=await (apply_move(ctx,group,a,was_pending) if group["source"] else apply_skip(ctx,client,a,cfg,was_pending))
                plan["applied" if ok else "held"]+=1
                plan["group_applied"]+=int(ok)
                plan["item"]+=1; plan["pending"]=False; await checkpoint(db,plan)
            else:
                if group["source"] and group.get("all_files") and plan["group_applied"]==len(group["actions"]):
                    await retire(ctx,group)
                plan["pos"]+=1; plan["item"]=0; plan["started"]=False; plan["group_applied"]=0
                await checkpoint(db,plan)
        if (plan["applied"]+plan["held"])%20==0:
            await _edit(status,summary(plan),None)
        await asyncio.sleep(.02)
    plan["status"]="complete"; await checkpoint(db,plan)
    ctx.filmrepair_preserve=False

async def command(ctx,client,args,say):
    from handlers import _edit
    action=args[0].lower() if args else "status"
    if action=="all":
        if len(args)!=1:
            await say("Usage: /filmrepair all (targeted preview; no deep mode)."); return
        action="preview"
    if not hasattr(ctx.store,"db"):
        await say("Film repair requires MongoStore."); return
    db=ctx.store.db
    if action=="stop":
        if ctx.maintenance=="filmrepair":
            ctx.filmrepair_stop=True; await say("Stop requested; current item will finish.")
        else: await say("No film repair running.")
        return
    if action=="identitymap":
        try: await say(f"Verified movie mappings: {len(read_manifest()):,}. No external requests by the bot.")
        except ValueError as e: await say(escape(str(e)))
        return
    plan=await state(db)
    if action=="status":
        await say(summary(plan) if plan else "No film repair plan. /filmrepair all · /filmrepair identitymap")
        return
    if action=="review":
        if not plan:
            await say("No film repair preview."); return
        try: page=max(1,int(args[1])) if len(args)>1 else 1
        except ValueError:
            await say("Usage: /filmrepair review PAGE"); return
        total=plan["proposed"]; start=(page-1)*10; rows=[]; i=0
        for group in plan["groups"]:
            before=group["source"]["t"] if group["source"] else "Unreadable skip"
            for a in group["actions"]:
                if start<=i<start+10:
                    rows.append(f"{i+1}. <code>{escape(a['uid'][:80])}</code>\n{escape(before[:65])} → {escape(a['title'][:65])} ({a['year'] or '-'})")
                i+=1
        await say(f"<b>Proposed actions {start+1}–{min(start+10,total)} of {total:,}</b>\n"+("\n".join(rows) or "No actions on this page."))
        return
    if ctx.maintenance or ctx.index_job or not ctx.ready:
        await say("Another job is running or startup is incomplete."); return
    if action=="cancel":
        if not plan or plan["status"] not in ("applying","paused") or plan["pending"]:
            await say("Only a stopped approved repair with no pending write can be cancelled. Resume a pending write first."); return
        plan["status"]="cancelled"; await checkpoint(db,plan)
        ctx.filmrepair_preserve=False
        await say("Cancelled. Previously committed repairs remain; cancellation is not undo."); return
    if action=="discard":
        if plan and plan["pending"]:
            await say("Pending write must be recovered with /filmrepair resume."); return
        if plan and plan["status"] in ("applying","paused"):
            await say("Approved job cannot be discarded; resume to finish safely."); return
        await db.settings.delete_one({"_id":STATE}); await say("Preview discarded."); return
    if action not in ("preview","apply","resume"):
        await say("/filmrepair all (or preview) · /filmrepair apply TOKEN · /filmrepair resume · /filmrepair status · /filmrepair stop · /filmrepair discard"); return
    ctx.maintenance="filmrepair"; ctx.filmrepair_stop=False
    try:
        cfg=await ctx.store.settings(); mappings=read_manifest()
        if action=="preview":
            if plan and plan["status"] in ("applying","paused"):
                await say("Existing approved repair; /filmrepair resume first."); return
            status=await say("Preparing targeted read-only catalogue preview…")
            plan=await preview(ctx,client,cfg,mappings,status)
            if plan is None:
                await _edit(status,"Preview stopped; no catalogue changes.",None); return
            await save(db,plan); await _edit(status,summary(plan),None); return
        if not plan or (action=="apply" and (plan["status"]!="preview" or len(args)!=2 or args[1]!=plan["token"])) or (action=="resume" and plan["status"] not in ("applying","paused")):
            await say("No matching approved preview or interrupted job. /filmrepair status"); return
        if plan["config"]!=fingerprint(cfg,mappings):
            await say("Parser rules or manifest changed. Do not apply stale evidence; restore the previous policy before resuming an approved job."); return
        plan["status"]="applying"; await checkpoint(db,plan)
        ctx.filmrepair_preserve=True
        status=await say(summary(plan))
        await run_apply(ctx,client,plan,cfg,status)
        await _edit(status,summary(plan),None)
    except Exception:
        log.exception("Film repair stopped")
        await say("Film repair stopped with an error. Check logs and /filmrepair status; an approved job can resume.")
    finally:
        ctx.maintenance=None
