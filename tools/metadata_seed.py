"""Offline seed; Mongo is read only. No image downloads and no runtime TMDB requests."""
import json, os, sys, time, urllib.request, urllib.parse, urllib.error
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from normalize import normalize
from movie_identity_audit import TMDB

CAP=1000
def main():
    from pymongo import MongoClient
    db=MongoClient(os.environ["FILM_MONGO_URI"],serverSelectionTimeoutMS=20000)[os.getenv("FILM_DB") or "moviebot"]
    token=os.environ["TMDB_READ_TOKEN"]
    tmdb=TMDB(token,5000)
    top=list(db.daily.aggregate([{"$match":{"d":{"$gte":(date.today()-timedelta(days=30)).isoformat()}}},{"$group":{"_id":"$f","n":{"$sum":"$n"}}},{"$sort":{"n":-1}},{"$limit":1800}]))
    ids=[r["_id"] for r in top]
    docs={r["_id"]:r for r in db.films.find({"_id":{"$in":ids},"y":{"$type":"int"}},{"t":1,"y":1})}
    ranked=[docs[i] for i in ids if i in docs]
    ranked.extend(db.films.find({"y":{"$type":"int"},"n":{"$gt":0}},{"t":1,"y":1}).sort([("h",-1),("n",-1)]).limit(1800))
    seen=set(); out={}; checked=0; errors=0
    for d in ranked:
        if len(out)>=CAP or checked>=2000 or tmdb.calls>=4900: break
        fid,t,y=d["_id"],d.get("t"),d.get("y")
        if fid in seen or not t or not y or not 1888<=y<=2100: continue
        seen.add(fid); checked+=1
        try:
            rows=tmdb.search(t)
            matches={r["id"]:r for r in (rows or []) if not r.get("adult") and str(r.get("release_date",""))[:4]==str(y) and normalize(t) in (normalize(r.get("title")),normalize(r.get("original_title")))}
            if len(matches)!=1: continue
            r=next(iter(matches.values()))
            req=urllib.request.Request("https://api.themoviedb.org/3/movie/"+str(r["id"])+"?language=en-US",headers={"Authorization":"Bearer "+token,"Accept":"application/json"})
            time.sleep(.25)
            with urllib.request.urlopen(req,timeout=15) as resp: raw=resp.read(1024*1024+1)
            if len(raw)>1024*1024: continue
            m=json.loads(raw)
            if m.get("id")!=r["id"] or str(m.get("release_date",""))[:4]!=str(y) or normalize(t) not in (normalize(m.get("title")),normalize(m.get("original_title"))): continue
            if not m.get("poster_path"): continue
            out[fid]={"title":t,"year":y,"tmdb":r["id"],"poster":m["poster_path"],"rating":round(float(m.get("vote_average") or 0),1),"votes":int(m.get("vote_count") or 0),"runtime":m.get("runtime"),"genres":[g["name"] for g in m.get("genres",[])][:3],"overview":str(m.get("overview") or "")[:500]}
        except (urllib.error.URLError,TimeoutError,ValueError,KeyError,RuntimeError): errors+=1
        if checked%50==0: print(f"Checked {checked}; verified {len(out)}; errors {errors}",flush=True)
    if not out: raise SystemExit("No verified metadata; refusing empty seed")
    Path("movie-metadata.json").write_text(json.dumps(out,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(f"Seed complete: {len(out)} verified of {checked} checked; {errors} errors. No Mongo writes.",flush=True)
if __name__=="__main__": main()
