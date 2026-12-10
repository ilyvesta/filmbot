"""Fetch artwork for existing verified TMDB IDs only; no catalogue or identity changes."""
import json,os,re,sys,time,urllib.request,urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
kind=sys.argv[1]
if kind not in ("movie","tv"):raise ValueError("Unknown kind")
seed=Path("movie-metadata.json" if kind=="movie" else "series-metadata.json")
obj=json.loads(seed.read_text()); rows=obj if kind=="movie" else obj["entries"]
token=os.environ["TMDB_READ_TOKEN"]
valid=re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|png|webp)",re.I)
assert len(rows)==2000
def one(item):
    key,r=item
    ident=r["tmdb"]
    for attempt in range(3):
        try:
            req=urllib.request.Request(f"https://api.themoviedb.org/3/{kind}/{ident}?language=en-US",headers={"Authorization":"Bearer "+token,"Accept":"application/json"})
            with urllib.request.urlopen(req,timeout=15) as resp:v=json.loads(resp.read(2*1024*1024))
            if v.get("id")!=ident:return key,None,"identity_error"
            path=v.get("backdrop_path")
            if path is None:return key,None,"no_backdrop"
            if not isinstance(path,str) or not valid.fullmatch(path):return key,None,"invalid_path"
            return key,path,"ok"
        except (OSError,ValueError) as exc:
            if isinstance(exc,urllib.error.HTTPError) and exc.code in (401,403):raise RuntimeError("TMDB credentials rejected")
            if attempt<2:time.sleep(2*(attempt+1))
    return key,None,"lookup_error"
out={};status={}
# A small bounded pool avoids a burst of requests and no production credentials are needed.
with ThreadPoolExecutor(max_workers=4) as pool:
    for i,(key,path,reason) in enumerate(pool.map(one,rows.items()),1):
        status[reason]=status.get(reason,0)+1
        if path:out[key]={"tmdb":rows[key]["tmdb"],"backdrop":path}
        if i%100==0:print("BACKDROP_PROGRESS",i,status,flush=True)
summary={"kind":kind,"checked":len(rows),"available":len(out),"status":status,"database_writes":0}
Path("backdrop-summary.json").write_text(json.dumps(summary,indent=2)+"\n")
Path("backdrops.json").write_text(json.dumps(out,separators=(",",":"))+"\n")
print("BACKDROP_COMPLETE",json.dumps(summary),flush=True)
if status.get("lookup_error",0)>10 or status.get("identity_error",0) or status.get("invalid_path",0):raise RuntimeError("Too many failed lookups or invalid identity; do not publish")
