"""Read-only offline expansion, retaining every original verified card."""
from pathlib import Path
import os,sys,json,time,re,urllib.request,urllib.parse,urllib.error
from collections import defaultdict,Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from normalize import normalize
from movie_cards import MovieCards,valid_card
from pymongo import MongoClient

CAP=2000
def main():
    path=Path("movie-metadata.json")
    original=json.loads(path.read_text(encoding="utf-8"))
    if len(original)!=1000 or len(MovieCards().rows)!=1000:raise RuntimeError("Unexpected original metadata seed")
    out=dict(original);seen={r["tmdb"] for r in original.values()};attempted=set();calls=0;errors=Counter();counts=Counter()
    db=MongoClient(os.environ["FILM_MONGO_URI"],serverSelectionTimeoutMS=15000)[os.getenv("FILM_DB") or "moviebot"]
    by=defaultdict(list)
    for d in db.films.find({"y":{"$type":"int"},"n":{"$gt":0}},{"t":1,"y":1,"n":1,"h":1},batch_size=1000):by[(normalize(d["t"]),d["y"])].append(d)
    token=os.environ["TMDB_READ_TOKEN"]
    def get(path,params=None):
        nonlocal calls
        if calls>=7000:raise RuntimeError("Request budget exhausted")
        calls+=1;time.sleep(.25)
        url="https://api.themoviedb.org/3/"+path+"?"+urllib.parse.urlencode(params or {})
        req=urllib.request.Request(url,headers={"Authorization":"Bearer "+token,"Accept":"application/json"})
        try:
            with urllib.request.urlopen(req,timeout=20) as resp:raw=resp.read(2*1024*1024+1)
            if len(raw)>2*1024*1024:raise ValueError("Oversized response")
            return json.loads(raw)
        except (OSError,ValueError,TimeoutError) as e:
            errors[type(e).__name__]+=1
            if isinstance(e,urllib.error.HTTPError) and e.code==429:time.sleep(15)
            return None
    def year(m):
        y=str(m.get("release_date") or "")[:4]
        return int(y) if y.isdigit() and 1888<=int(y)<=2100 else None
    def exact(m,d):
        return not m.get("adult") and year(m)==d["y"] and normalize(d["t"]) in (normalize(m.get("title")),normalize(m.get("original_title")))
    def add(m,source):
        ident=m.get("id")
        if not ident or ident in seen or ident in attempted or not year(m) or m.get("adult"):return
        attempted.add(ident)
        ds={d["_id"]:d for title in (m.get("title"),m.get("original_title")) if title for d in by[(normalize(title),year(m))] if d["_id"] not in out}
        if not ds:return
        for d in sorted(ds.values(),key=lambda d:(-d.get("n",0),-d.get("h",0),d["_id"])):
            if calls>=6980:return
            # Do not choose a movie on ranking alone, even when year matches.
            matches={}
            complete=True
            for page in range(1,4):
                r=get("search/movie",{"query":d["t"],"year":d["y"],"page":page,"language":"en-US","include_adult":"false"})
                if not r or r.get("total_pages",1)>3:complete=False;break
                for v in r.get("results",[]):
                    if exact(v,d):matches[v["id"]]=v
                if page>=r.get("total_pages",1):break
            if not complete or set(matches)!={ident}:continue
            v=get(f"movie/{ident}",{"language":"en-US"})
            if not v or v.get("id")!=ident or not exact(v,d):continue
            card={"title":d["t"],"year":d["y"],"tmdb":ident,"poster":v.get("poster_path"),"rating":round(float(v.get("vote_average") or 0),1),"votes":int(v.get("vote_count") or 0),"runtime":v.get("runtime"),"genres":[g["name"] for g in v.get("genres",[])][:3],"overview":str(v.get("overview") or "")[:500]}
            if not valid_card(card):continue
            out[d["_id"]]=card;seen.add(ident);counts[source]+=1
            if len(out)%100==0:print("FILM_EXPAND_PROGRESS "+json.dumps({"total":len(out),"added":len(out)-1000,"sources":dict(counts),"requests":calls}),flush=True)
            break
    def pool(source,endpoint,params,quota,pages):
        for page in range(1,pages+1):
            if len(out)>=CAP or counts[source]>=quota or calls>=6980:break
            r=get(endpoint,{"page":page,"language":"en-US",**params})
            if not r:break
            for m in r.get("results",[]):
                if len(out)>=CAP or counts[source]>=quota or calls>=6980:break
                add(m,source)
            if page>=min(500,r.get("total_pages",1)):break
        print("FILM_EXPAND_POOL "+json.dumps({"source":source,"total":len(out),"selected":counts[source],"requests":calls}),flush=True)
    pool("trending","trending/movie/week",{},250,70)
    pool("historical","discover/movie",{"sort_by":"vote_count.desc","include_adult":"false"},350,170)
    pool("popular","movie/popular",{},400,200)
    if len(out)<CAP:pool("popular","movie/popular",{},1000,450)
    if len(out)<CAP:pool("historical","discover/movie",{"sort_by":"vote_count.desc","include_adult":"false"},1000,400)
    assert all(out.get(k)==v for k,v in original.items())
    path.write_text(json.dumps(out,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    verified=MovieCards()
    if len(verified.rows)!=len(out):raise RuntimeError("Loader rejected expanded records")
    summary={"original_retained":len(original),"added":len(out)-len(original),"total":len(out),"sources":dict(counts),"requests":calls,"errors":dict(errors),"bytes":path.stat().st_size,"database_writes":0}
    Path("film-metadata-expansion.json").write_text(json.dumps(summary,indent=2))
    print("FILM_EXPAND_COMPLETE "+json.dumps(summary),flush=True)
    if len(out)!=CAP:raise RuntimeError("Incomplete seed; do not publish")
if __name__=="__main__":main()
