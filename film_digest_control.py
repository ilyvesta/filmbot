"""FilmBot's lightweight cached schedule and deadline publisher."""
import asyncio,html,time,logging
from datetime import datetime,timezone
from pymongo.errors import DuplicateKeyError
from film_release_schedule import local_now,status,popularity
log=logging.getLogger(__name__)

def col(ctx):return ctx.store.db["film_digest_control"]

async def snapshot(ctx):
    r=await col(ctx).find_one({"_id":"schedule"}) or {}
    data=r.get("data") or {}
    return data if data.get("schema")==1 and 0<=time.time()-float(data.get("fetched_at",0))<=86400 else {}

def rank(entries,ids):
    return sorted(dict.fromkeys(x for x in ids if x in entries),key=lambda x:(-popularity(entries[x]),str(entries[x].get("title","")).casefold(),x))

async def scores(ctx):
    from normalize import normalize
    data=await snapshot(ctx)
    result={r["fid"]:r["popularity"] for r in data.get("movies",[]) if r.get("fid")}
    extra=data.get("recent_scores") or {}
    if extra:
        live=await ctx.store.get_films_by_ids(list(extra))
        for fid,r in extra.items():
            d=live.get(fid)
            if d and d.get("year")==r["year"] and normalize(d.get("title"))==normalize(r["title"]):result.setdefault(fid,r["popularity"])
    return result

async def scheduled_home_ids(ctx):
    return {r["fid"] for r in (await snapshot(ctx)).get("movies",[]) if r.get("fid") and any(e["kind"] in ("digital","physical") for e in r.get("events",[]))}

async def saved(ctx,since,now=None):
    r=await col(ctx).find_one({"_id":"draft"}) or {}
    if r.get("day")==local_now(now).date().isoformat() and r.get("since")==float(since):return r.get("included",[]),r.get("excluded",[])
    return [],[]

def restore_order(ranked,prior,cap):
    # Preserve the relative order of selected survivors; append newly eligible titles.
    available=set(ranked)
    first=list(dict.fromkeys(x for x in prior if x in available))
    return (first+[x for x in ranked if x not in first])[:cap]

async def saved_order(ctx,since,now=None):
    row=await col(ctx).find_one({"_id":"draft"}) or {}
    if row.get("day")!=local_now(now).date().isoformat() or row.get("since")!=float(since):return []
    return row.get("manual_order",[])

async def remember(ctx,d):
    if d["mode"]!="new":return
    await col(ctx).update_one({"_id":"draft"},{"$set":{"day":local_now().date().isoformat(),"since":float(d["since"]),"included":d.get("included",[])[:30],"excluded":d.get("excluded",[])[:300],"manual_order":list(d.get("order",[]))[:30] if d.get("manual_order") else []}},upsert=True)

def choose(entries,cap,included,excluded):
    ranked=rank(entries,[x for x in entries if x not in excluded])
    pinned=[x for x in ranked if x in included]
    return rank(entries,(pinned+[x for x in ranked if x not in pinned])[:cap])

def due(now=None):
    n=local_now(now);d=n.replace(hour=13,minute=0,second=0,microsecond=0)
    return d.timestamp() if n>=d else None

async def publish(ctx,client,draft,send,now=None):
    if not hasattr(ctx,"film_digest_lock"):ctx.film_digest_lock=asyncio.Lock()
    async with ctx.film_digest_lock:
        s=await ctx.store.settings();post=s.get("digest_post") or {}
        if not s.get("digest_enabled") or not s.get("digest_channel"):return False,"Digest disabled or channel missing."
        if draft["mode"]=="edit":
            if not post.get("message_id") or draft["until"]<float(post.get("until") or 0):return False,"Refresh the post preview."
            return await send(ctx,client,draft)
        day=local_now(now).date().isoformat()
        if post.get("sent_at") and local_now(datetime.fromtimestamp(post["sent_at"],timezone.utc)).date().isoformat()==day:return False,"Today's Digest is already posted."
        if not draft["order"]:return False,"Nothing selected."
        last=s.get("digest_last_cutoff")
        if last is not None and float(last)!=float(draft["since"]):return False,"Refresh the Digest window."
        key="publish:"+day
        try:await col(ctx).insert_one({"_id":key,"status":"pending","created":time.time(),"since":draft["since"],"until":draft["until"],"channel":s["digest_channel"]})
        except DuplicateKeyError:return False,"Today's Digest is already claimed."
        try:ok,info=await send(ctx,client,draft)
        except Exception:
            ok,info=False,"Publication outcome needs review."
            log.warning("Film Digest send outcome requires review")
        await col(ctx).update_one({"_id":key,"status":"pending"},{"$set":{"status":"sent" if ok else "review","completed":time.time()}})
        return ok,info

async def deadline_draft(ctx,now=None):
    from handlers import build_digest_draft
    cutoff=due(now);s=await ctx.store.settings()
    if cutoff is None or not s.get("digest_enabled") or not s.get("digest_channel") or not s.get("film_digest_deadline",True):return None
    day=local_now(now).date().isoformat()
    if await col(ctx).find_one({"_id":"publish:"+day}):return None
    post=s.get("digest_post") or {}
    if post.get("sent_at") and local_now(datetime.fromtimestamp(post["sent_at"],timezone.utc)).date().isoformat()==day:return None
    since=float(s["digest_last_cutoff"]) if s.get("digest_last_cutoff") is not None else cutoff-86400
    if since>=cutoff:return None
    if getattr(ctx,"digest_empty_check",0)>time.monotonic():return None
    d=await build_digest_draft(ctx,since,cutoff)
    if not d["order"]:
        ctx.digest_empty_check=time.monotonic()+300
        return None
    return d

async def deadline_tick(ctx,client,now=None):
    from handlers import digest_publish
    d=await deadline_draft(ctx,now)
    if not d:return {"status":"nothing_due"}
    ok,_=await digest_publish(ctx,client,d,now=now)
    if not ok:
        claim=await col(ctx).find_one({"_id":"publish:"+local_now(now).date().isoformat()}) or {}
        if claim.get("status") in ("pending","sent"):return {"status":"already_claimed"}
    return {"status":"sent" if ok else "not_sent"}

def schedule_text(data,view,now=None,include_available_cinema=True):
    groups={"missing":{"missing","awaiting","identity_review"},"upcoming":{"upcoming_home","expected_today"},"cinema":{"theatrical_only"}}
    movies=[]
    for r in data.get("movies",[]):
        st=status(r,now)
        if view=="cinema":
            if (include_available_cinema or st!="available") and any(e["kind"] in ("theatrical","limited_theatrical") for e in r.get("events",[])):movies.append((r,st))
        elif st in groups[view] and r.get("events"):movies.append((r,st))
    lines=[f"<b>Vesta · Film {view}</b>",f"{len(movies)} productions · dates are regional, not availability promises."]
    for r,st in movies[:25]:
        events=[e for e in r["events"] if (e["kind"] in ("digital","physical"))==(view!="cinema")]
        dates=", ".join(f"{e['date']} {e['kind']} ({e['region']})" for e in events[:3])
        lines.append(f"{html.escape(r['title'][:90])} · {html.escape(st.replace('_',' '))}\n{html.escape(dates)}")
    while len("\n".join(lines))>3800:lines.pop()
    return "\n".join(lines)

async def control(ctx,client,cb,show,act):
    from ui import Btn,digest_settings_screen
    if not ctx.is_admin(cb.from_user.id):
        await cb.answer("Admins only.",show_alert=True);return
    if act in ("deadline","briefing"):
        key="film_digest_deadline" if act=="deadline" else "film_schedule_briefing"
        s=await ctx.settings();await ctx.set_setting(key,not s.get(key,True))
        t,r=digest_settings_screen(await ctx.settings());await show(t,r)
    else:
        data=await snapshot(ctx)
        if data:
            from film_release_schedule import reconcile
            data=await reconcile(ctx.store,data)
        await show(schedule_text(data,act) if data else "Film schedule unavailable. The external refresh has not supplied a recent snapshot.",[[Btn("Back","dg:menu")]])
    await cb.answer()

async def briefing(ctx,client,now=None):
    n=local_now(now)
    if n.hour<8 or not (await ctx.settings()).get("film_schedule_briefing",True):return
    key="briefing:"+n.date().isoformat()
    if await col(ctx).find_one({"_id":key}):return
    data=await snapshot(ctx)
    if not data:return
    # A bounded live catalogue read prevents already indexed films reappearing.
    from film_release_schedule import reconcile
    data=await reconcile(ctx.store,data)
    sections=[("Missing / identity review","missing"),("Expected home releases","upcoming"),("Cinema releases","cinema")]
    lines=["<b>Vesta · Daily film release briefing</b>","Catalogue checked before this briefing; regional dates are not availability promises."]
    for title,view in sections:
        text=schedule_text(data,view,n,include_available_cinema=False).splitlines()
        lines.extend(["",f"<b>{title}</b>",*text[1:2],*text[2:12]])
    while len("\n".join(lines))>3800:lines.pop()
    try:await col(ctx).insert_one({"_id":key,"status":"pending","created":time.time()})
    except DuplicateKeyError:return
    from handlers import notify_admins
    await notify_admins(ctx,client,"\n".join(lines))
    await col(ctx).update_one({"_id":key},{"$set":{"status":"attempted"}})

async def run(ctx,client):
    registered=False
    next_brief=0
    while True:
        await asyncio.sleep(60)
        if not getattr(ctx,"ready",False):continue
        try:
            if not registered and getattr(ctx,"bot_id",None):
                await col(ctx).update_one({"_id":"runtime"},{"$set":{"protocol":1,"bot_id":int(ctx.bot_id),"username":ctx.bot_username}},upsert=True)
                registered=True
            await deadline_tick(ctx,client)
            if time.monotonic()>=next_brief:
                next_brief=time.monotonic()+600
                await briefing(ctx,client)
        except Exception:log.exception("Film Digest worker failed")

async def upcoming_notice(ctx,query,now=None):
    """Cached TMDB dates; no provider request on the user search path."""
    from film_release_schedule import upcoming_match,day_value,reconcile
    data=await snapshot(ctx)
    row=upcoming_match(data,query,now)
    if not row:return None
    checked=await reconcile(ctx.store,{"movies":[dict(row)]})
    row=checked["movies"][0]
    if row["available"]:return None
    home=[e for e in row["events"] if e["kind"] in ("digital","physical")]
    first=min(e["date"] for e in home)
    events=[e for e in home if e["date"]==first]
    kind="digital" if any(e["kind"]=="digital" for e in events) else "physical"
    regions=", ".join(sorted({e["region"] for e in events if e["kind"]==kind})[:5])
    title=html.escape(row["title"])
    date_label=day_value(first).strftime("%d %B %Y")
    return (f"<b>{title} · expected home release</b>\n"
            f"TMDB lists {html.escape(kind)} release on {date_label} ({html.escape(regions)}). "
            "This is a regional release date, not a guarantee of when the film will be added to the bot.")
