"""Read-only, bounded FilmBot movie audit. Outputs reviewable JSON, never writes Mongo.
Run on GitHub Actions with a read-only FILM_MONGO_URI and TMDB_READ_TOKEN.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collections import defaultdict
from film_identity import (MAX_SOURCE_FILES, exact_tmdb_match, explicit_evidence,
                           video_evidence, source_digest)
from index import film_id
from normalize import normalize

class TMDB:
    def __init__(self, token, limit):
        self.token, self.limit, self.calls = token, limit, 0

    def search(self, title):
        rows = []
        for page in range(1, 4):
            if self.calls >= self.limit:
                raise RuntimeError("TMDB request limit reached")
            self.calls += 1
            url = "https://api.themoviedb.org/3/search/movie?" + urllib.parse.urlencode(
                {"query": title, "language":"en-US", "include_adult":"false", "page":page})
            request = urllib.request.Request(url, headers={"Authorization":"Bearer "+self.token,
                                                           "Accept":"application/json"})
            time.sleep(.25)
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError("Oversized TMDB response")
            data = json.loads(raw)
            total = int(data["total_pages"])
            if total > 3:
                return None
            rows.extend(data["results"])
            if page >= total:
                return rows
        return None

def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)

def examine(db, source, target, tmdb, promos):
    title, year = target["t"], target["y"]
    result = {"title":title,"year":year,"source":source["_id"],"target":target["_id"],
              "source_count":source.get("n"),"status":"review_only"}
    if source.get("locked") or target.get("locked"):
        return dict(result, reason="manual lock"), None
    if (source["_id"] != film_id(normalize(title), None)
            or target["_id"] != film_id(normalize(title), year)):
        return dict(result, reason="noncanonical internal identity"), None
    files = list(db.files.find({"f":source["_id"]}, {"n":1,"x":1,"z":1,"c":1,"m":1,"cap":1}).limit(MAX_SOURCE_FILES+1))
    if not files or len(files) > MAX_SOURCE_FILES or len(files) != source.get("n"):
        return dict(result, reason="source count changed or exceeds bound"), None
    target_files = list(db.files.find({"f":target["_id"]}, {"n":1,"x":1}).limit(MAX_SOURCE_FILES))
    result["explicit_source_files"] = sum(explicit_evidence(f,title,year,promos) for f in files)
    candidates = tmdb.search(title)
    result["tmdb_candidates"] = [{"id":r["id"],"title":r.get("title"),"year":str(r.get("release_date",""))[:4]}
                                 for r in (candidates or []) if normalize(title) in {normalize(r.get("title")),normalize(r.get("original_title"))}]
    if candidates is None:
        return dict(result,reason="TMDB search too broad"),None
    matched = exact_tmdb_match(title,year,candidates)
    if matched:
        result["tmdb_unique_match"] = matched["id"]
    if not all(explicit_evidence(f,title,year,promos) for f in files):
        # TMDB candidates are useful for review but a yearless filename is
        # not independent proof, even if TMDB has one matching title.
        return dict(result, reason="one or more source files lack explicit matching year/title"), None
    if not any(video_evidence(f,title,year,promos) for f in files) or not any(video_evidence(f,title,year,promos) for f in target_files):
        return dict(result, reason="no matching video evidence on both sides"), None
    if not matched:
        return dict(result, reason="TMDB exact production ambiguous or absent"), None
    row = {"source":source["_id"],"target":target["_id"],"title":title,"year":year,
           "tmdb_id":matched["id"],"source_count":len(files),"source_digest":source_digest(files),
           "evidence":"unique_exact_tmdb_title_year_and_all_source_filenames","verified":True}
    return dict(result,status="strong_candidate",tmdb_id=matched["id"]), row

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--limit", type=int, default=10000)
    ap.add_argument("--max-requests", type=int, default=12000)
    ap.add_argument("--max-minutes", type=int, default=240)
    args = ap.parse_args()
    if min(args.offset,args.limit,args.max_requests,args.max_minutes) < 0:
        ap.error("Bounds must be nonnegative")
    uri, token = os.getenv("FILM_MONGO_URI"), os.getenv("TMDB_READ_TOKEN")
    if not uri or not token:
        raise SystemExit("Missing FILM_MONGO_URI or TMDB_READ_TOKEN repository secret; no database accessed.")
    from pymongo import MongoClient
    db = MongoClient(uri,serverSelectionTimeoutMS=20000)[os.getenv("FILM_DB") or "moviebot"]
    cfg = db.settings.find_one({"_id":"main"},{"custom_promos":1}) or {}
    promos = cfg.get("custom_promos") or []
    groups = defaultdict(list)
    for d in db.films.find({},{"t":1,"y":1,"n":1,"locked":1},batch_size=2000):
        groups[normalize(d.get("t"))].append(d)
    candidates = []
    for key, rows in sorted(groups.items()):
        yearless = [r for r in rows if r.get("y") is None]
        dated = [r for r in rows if type(r.get("y")) is int]
        if key and yearless and dated:
            candidates.append((key,yearless,dated))
    output = Path("movie-identity-audit")
    output.mkdir(exist_ok=True)
    report, mappings = [], []
    tmdb = TMDB(token,args.max_requests)
    started = time.monotonic()
    selected = candidates[args.offset:args.offset+args.limit]
    for i,(key,yearless,dated) in enumerate(selected):
        if time.monotonic()-started >= args.max_minutes*60 or tmdb.calls >= args.max_requests:
            break
        if len(yearless)!=1 or len(dated)!=1:
            result, row = {"title":key,"status":"review_only","reason":"multiple local identities"},None
        else:
            try:
                result,row = examine(db,yearless[0],dated[0],tmdb,promos)
            except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError) as e:
                result,row = {"title":key,"status":"retry","reason":type(e).__name__},None
        report.append(result)
        if row:
            mappings.append(row)
            print("STRONG_MOVIE_CANDIDATE "+json.dumps(row,ensure_ascii=False),flush=True)
        if (i+1)%100==0:
            print(f"Checked {i+1}/{len(selected)}; strong candidates {len(mappings)}; requests {tmdb.calls}. No database writes.",flush=True)
            save(output/"report.json",{"total":len(candidates),"offset":args.offset,"checked":len(report),"rows":report})
            save(output/"proposed-movie-identities.json",{"schema":1,"mappings":mappings})
    save(output/"report.json",{"total":len(candidates),"offset":args.offset,"checked":len(report),"next_offset":args.offset+len(report),"requests":tmdb.calls,"rows":report})
    save(output/"proposed-movie-identities.json",{"schema":1,"mappings":mappings})
    print(f"Checked {len(report)}/{len(selected)}; strong candidates {len(mappings)}; requests {tmdb.calls}. No database writes.",flush=True)

if __name__=="__main__":
    main()
