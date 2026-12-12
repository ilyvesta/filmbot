"""External FilmBot release discovery. Digital/physical are distinct from cinema."""
import asyncio, math, os
from datetime import date,datetime,timedelta,timezone
import aiohttp

LAGOS=timezone(timedelta(hours=1))
REGIONS=("US","GB","NG","IN","KR")
KINDS={2:"limited_theatrical",3:"theatrical",4:"digital",5:"physical"}
MAX_MOVIES=180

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
    from movie_cards import MovieCards
    from parse import VIDEO_EXTS
    cards=MovieCards();reverse={}
    for fid,row in cards.rows.items():reverse.setdefault(row["tmdb"],[]).append(fid)
    for row in data["movies"]:
        ids=reverse.get(row["tmdb"],[])
        row["fid"]=None;row["available"]=False
        if len(ids)!=1:continue
        fid=ids[0];doc=await store.get_film(fid)
        if not doc or not cards.get(fid,doc["title"],doc["year"]):continue
        row["fid"]=fid
        row["available"]=any((f.ext or "").casefold() in VIDEO_EXTS for f in await store.film_files(fid))
    return data
