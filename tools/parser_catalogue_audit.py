"""Read-only full catalogue parser census. No title/filename/UID/credential output."""
from __future__ import annotations
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pymongo import MongoClient
from parse import parse_filename, parse_best, is_junk, VIDEO_EXTS, SUB_EXTS
from normalize import normalize
from film_repair import proposed_prefix_move

def audit(db):
    counts=Counter()
    config=db.settings.find_one({"_id":"main"},{"custom_promos":1,"parser_rules":1,"index_series":1}) or {}
    films={d["_id"]:d for d in db.films.find({},{"t":1,"y":1,"n":1,"locked":1},batch_size=2000)}
    counts["film_identities"]=len(films)
    counts["starting_file_count"]=db.files.count_documents({})
    actual=Counter(); candidates=Counter(); destinations=defaultdict(set); evidence=set()
    for d in db.files.find({},{"f":1,"n":1,"x":1,"cap":1},batch_size=1000):
        counts["files_examined"]+=1
        sid=d.get("f"); actual[sid]+=1; s=films.get(sid)
        if not s:
            counts["orphan_files"]+=1; continue
        if s.get("locked"): counts["locked_files"]+=1
        ext=str(d.get("x") or "").lower()
        raw=d.get("n") or ""
        p=parse_best(raw,d.get("cap"),promos=config.get("custom_promos") or [],rules=config.get("parser_rules"))
        if ext not in VIDEO_EXTS|SUB_EXTS: counts["nonmedia_or_unknown_extension"]+=1
        if p.kind=="series": counts["series_routed_to_film"]+=1
        elif is_junk(p.title) or not normalize(p.title): counts["unreadable"]+=1
        else:
            same_title=normalize(p.title)==normalize(s.get("t"))
            same_year=p.year==s.get("y")
            counts["exact_title_year" if same_title and same_year else "title_or_year_difference"]+=1
            if not same_title: counts["title_difference"]+=1
            if not same_year: counts["year_difference"]+=1
            # Source-independent target evidence must be video with a dated,
            # agreeing filename, as required by the production preview.
            if ext in VIDEO_EXTS and s.get("y") and same_title and same_year:
                fp=parse_filename(raw)
                if fp.kind=="movie" and fp.year==s["y"] and normalize(fp.title)==normalize(s.get("t")):
                    evidence.add(sid)
            if not same_title:
                a,_=proposed_prefix_move(s,d,config)
                if a:
                    candidates[sid]+=1; destinations[sid].add(a["target"])
        if counts["files_examined"]%25000==0:
            print(f"Examined {counts['files_examined']:,} film files; read only.",flush=True)
    for sid,n in candidates.items():
        ds=destinations[sid]
        if n==actual[sid]==films[sid].get("n") and len(ds)==1:
            t=next(iter(ds))
            if t in evidence and not films[t].get("locked") and films[t].get("n",0)>0:
                counts["complete_prefix_candidate_identities"]+=1
                counts["complete_prefix_candidate_files"]+=n
                continue
        counts["prefix_evidence_held_files"]+=n
    counts["count_mismatch_identities"]=sum(actual[sid]!=d.get("n") for sid,d in films.items())
    counts["ending_file_count"]=db.files.count_documents({})
    return dict(sorted(counts.items()))

def main():
    uri=os.environ.get("FILM_MONGO_URI")
    if not uri: raise SystemExit("FILM_MONGO_URI is not configured")
    try:
        with MongoClient(uri,serverSelectionTimeoutMS=30000) as client:
            result=audit(client[os.environ.get("FILM_DB") or "moviebot"])
    except Exception as exc:
        # Never log URI, connection strings, queries, or raw data.
        print("Audit stopped: "+type(exc).__name__,file=sys.stderr)
        raise SystemExit(1)
    Path("parser-audit").mkdir(exist_ok=True)
    Path("parser-audit/summary.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    print("Read-only census; candidates are NOT applied or a guarantee of identity.")
if __name__=="__main__": main()
