"""External FilmBot release discovery. Digital/physical are distinct from cinema."""
import asyncio, math, os
from datetime import date,datetime,timedelta,timezone
import aiohttp

LAGOS=timezone(timedelta(hours=1))
REGIONS=("US","GB","NG","IN","KR")
KINDS={2:"limited_theatrical",3:"theatrical",4:"digital",5:"physical"}
MAX_MOVIES=180
MAX_RECENT_SCORES=80

def local_now(now=None):
    now=now or datetime.now(LAGOS)
    return now.astimezone(LAGOS) if now.tzinfo else now.replace(tzinfo=LAGOS)

def day_value(value):
    try:return date.fromisoformat(str(value)[:10])
    except ValueError:return None

def popularity(row):
    try:
        v=float(row.get("popularity") or 0)
        return v if math.isfinite(v) and v>=0 else 0
    except (TypeError,ValueError):return 0

def release_events(data,start,end):
    events=set()
    for region in data.get("results",[]):
        country=region.get("iso_3166_1")
        if not isinstance(country,str) or len(country)!=2:continue
        for r in region.get("release_dates",[]):
            day=day_value(r.get("release_date"));kind=KINDS.get(r.get("type"))
            if kind and day and start<=day<=end:events.add((day.isoformat(),kind,country))
    return [{"date":d,"kind":k,"region":c} for d,k,c in sorted(events)]

def status(row,now=None):
    today=local_now(now).date()
    if row.get("available"):return "available"
    home=[day_value(e["date"]) for e in row.get("events",[]) if e["kind"] in ("digital","physical")]
    home=[d for d in home if d]
    if not home:return "theatrical_only" if row.get("events") else "unknown"
    if min(home)>today:return "upcoming_home"
    if min(home)==today:return "expected_today"
    if not row.get("fid"):return "identity_review"
    return "missing" if min(home)<today-timedelta(days=1) else "awaiting"

class API:
    def __init__(self,session,token):
        self.session=session;self.token=token;self.calls=0;self.gate=asyncio.Semaphore(4)
    async def get(self,path,params=None):
        self.calls+=1
        if self.calls>500:raise RuntimeError("Provider request budget exceeded")
        async with self.gate:
            for attempt in range(3):
                async with self.session.get("https://api.themoviedb.org/3/"+path,params=params or {},headers={"Authorization":"Bearer "+self.token}) as r:
                    if r.status==200:return await r.json()
                    if r.status not in (429,502,503,504) or attempt==2:raise RuntimeError("TMDB HTTP "+str(r.status))
                    try:delay=min(20,max(1,int(r.headers.get("Retry-After","2"))))
                    except ValueError:delay=2
                await asyncio.sleep(delay)

async def discover(api,now=None):
    today=local_now(now).date();start=today-timedelta(days=14);end=today+timedelta(days=14)
    pools={};trends={}
    for window in ("day","week"):
        for rank,r in enumerate((await api.get("trending/movie/"+window)).get("results",[]),1):
            if type(r.get("id")) is int and not r.get("adult"):
                trends.setdefault(r["id"],{})[window]=rank;pools[r["id"]]=r
    # Reserve discovery coverage in several markets, not just Hollywood.
    for region in REGIONS:
        for types in ("4|5","2|3"):
            for page in (1,2):
                data=await api.get("discover/movie",{"region":region,"with_release_type":types,"release_date.gte":start.isoformat(),"release_date.lte":end.isoformat(),"sort_by":"popularity.desc","include_adult":"false","page":page})
                for r in data.get("results",[]):
                    if type(r.get("id")) is int and r["id"]>0 and not r.get("adult"):pools[r["id"]]=r
                if page>=int(data.get("total_pages") or 1):break
    ranked=sorted(pools.values(),key=lambda r:(-popularity(r),r["id"]))[:MAX_MOVIES]
    async def details(row):
        tid=row["id"];d=await api.get(f"movie/{tid}",{"append_to_response":"release_dates"})
        if d.get("id")!=tid or d.get("adult"):return None
        events=release_events(d.get("release_dates") or {},start,end)
        return {"tmdb":tid,"title":str(d.get("title") or "")[:150],"original_title":str(d.get("original_title") or "")[:150],"premiere":d.get("release_date"),"popularity":popularity(d),"events":events,"trending":trends.get(tid,{})}
    rows=[]
    for i in range(0,len(ranked),8):
        rows.extend(r for r in await asyncio.gather(*(details(v) for v in ranked[i:i+8])) if r is not None)
    return {"schema":1,"fetched_at":local_now(now).timestamp(),"movies":sorted(rows,key=lambda r:(-r["popularity"],r["tmdb"])),"request_count":api.calls}

async def fetch_schedule():
    token=os.getenv("TMDB_READ_TOKEN")
    if not token:raise RuntimeError("TMDB_READ_TOKEN missing")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        return await asyncio.wait_for(discover(API(session,token)),timeout=240)

async def reconcile(store,data):
    """Recheck live catalogue, including productions outside the poster-card seed.

    Candidate IDs are bounded by the release pool. Exact dated title/original
    title matches are read-only; ambiguous provider/local identities stay held.
    """
    from movie_cards import MovieCards
    from parse import VIDEO_EXTS
    from index import film_id
    from normalize import normalize
    from collections import defaultdict
    cards=MovieCards();reverse=defaultdict(set);claims=defaultdict(set)
    for fid,card in cards.rows.items():reverse[card["tmdb"]].add(fid)
    candidates={}
    for row in data["movies"]:
        tid=row["tmdb"];day=day_value(row.get("premiere"))
        titles={normalize(row.get(k)) for k in ("title","original_title")}-{""}
        exact={film_id(t,day.year) for t in titles} if day else set()
        for fid in exact:claims[fid].add(tid)
        candidates[tid]=(titles,day,exact|reverse[tid])
    live=await store.get_films_by_ids(list({f for _,_,ids in candidates.values() for f in ids}))
    for row in data["movies"]:
        tid=row["tmdb"];titles,day,ids=candidates[tid]
        row["fid"]=None;row["available"]=False
        if len(reverse[tid])>1:continue
        matched=[]
        for fid in ids:
            doc=live.get(fid)
            if not doc:continue
            card=cards.rows.get(fid)
            if card and card["tmdb"]!=tid:continue
            if claims[fid]-{tid}:continue
            if cards.get(fid,doc["title"],doc["year"]) and fid in reverse[tid]:
                matched.append(fid)
            elif day and doc["year"]==day.year and normalize(doc["title"]) in titles:
                matched.append(fid)
        # Two exact language/title variants can coexist locally. Do not assign
        # a canonical ID in that case, but either verified video proves presence.
        if len(matched)==1:row["fid"]=matched[0]
        for fid in matched:
            if any((f.ext or "").casefold() in VIDEO_EXTS for f in await store.film_files(fid)):
                row["available"]=True;break
    return data

def upcoming_match(data,query,now=None):
    """Exact title (including a unique whitespace variant) and optional year.
    Never backdate, confuse cinema with home release, or promise availability.
    """
    import re
    from normalize import normalize
    text=normalize(query)
    m=re.fullmatch(r"(.+) ((?:19|20)\d{2})",text)
    title,year=(m.group(1),int(m.group(2))) if m else (text,None)
    if not title:return None
    matches={}
    compact=title.replace(" ","")
    def equivalent(name):
        if name==compact:return True
        # Common single duplicated-letter typo, only in sufficiently long titles.
        if min(len(name),len(compact))<6 or abs(len(name)-len(compact))!=1:return False
        longer,shorter=sorted((name,compact),key=len,reverse=True)
        return any(longer[i]==longer[i-1] and longer[:i]+longer[i+1:]==shorter for i in range(1,len(longer)))
    for row in data.get("movies",[]):
        names={normalize(row.get(k)).replace(" ","") for k in ("title","original_title")}
        day=day_value(row.get("premiere"))
        if any(equivalent(name) for name in names) and (year is None or (day and day.year==year)):
            matches[row["tmdb"]]=row
    if len(matches)!=1:return None
    row=next(iter(matches.values()))
    if status(row,now) not in ("upcoming_home","expected_today"):return None
    return row

async def score_recent(store,data,api):
    """Bounded external scoring for newly indexed films outside the release pool.
    Only exact live metadata or a unique provider title/year match is accepted.
    The score is not evidence of a new scheduled release.
    """
    from movie_cards import MovieCards
    from normalize import normalize
    from collections import Counter
    cards=MovieCards()
    reverse=Counter(r["tmdb"] for r in cards.rows.values())
    now=local_now().timestamp()
    rows=await store.digest_window_films(now-3*86400,now,limit=500)
    known={r["fid"] for r in data["movies"] if r.get("fid")}
    extra={};counts=Counter()
    for row in rows:
        fid=row["fid"]
        if fid in known:continue
        if len(extra)+counts["unresolved"]>=MAX_RECENT_SCORES:break
        year=row.get("year");title=row["title"]
        if type(year) is not int:counts["unresolved"]+=1;continue
        meta=cards.get(fid,title,year)
        if meta and reverse[meta["tmdb"]]==1:
            d=await api.get(f"movie/{meta['tmdb']}")
            if d.get("id")==meta["tmdb"] and not d.get("adult"):
                extra[fid]={"title":title,"year":year,"tmdb":meta["tmdb"],"popularity":popularity(d)}
                continue
        matches={}
        for page in range(1,4):
            d=await api.get("search/movie",{"query":title,"year":year,"include_adult":"false","page":page})
            pages=int(d.get("total_pages") or 1)
            if pages>3:matches={};break
            for r in d.get("results",[]):
                day=day_value(r.get("release_date"))
                if day and day.year==year and not r.get("adult") and normalize(title) in {normalize(r.get("title")),normalize(r.get("original_title"))} and type(r.get("id")) is int:
                    matches[r["id"]]=r
            if page>=pages:break
        if len(matches)==1:
            tid,r=next(iter(matches.items()))
            # A known metadata binding to another identity is a conflict.
            if any(v["tmdb"]==tid and k!=fid for k,v in cards.rows.items()):
                counts["unresolved"]+=1;continue
            extra[fid]={"title":title,"year":year,"tmdb":tid,"popularity":popularity(r)}
        else:counts["unresolved"]+=1
    # Do not score duplicate local bindings to the same provider identity.
    counts_by_id=Counter(r["tmdb"] for r in extra.values())
    data["recent_scores"]={fid:r for fid,r in extra.items() if counts_by_id[r["tmdb"]]==1}
    data["score_summary"]={"verified":len(data["recent_scores"]),"unresolved":counts["unresolved"],"duplicate_hold":len(extra)-len(data["recent_scores"])}
    return data
