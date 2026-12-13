"""Compare an authorized old SQLite export with today's film catalogue.
Read-only on BOTH databases. Never sends media, alters checkpoint files or
declares a file deliverable from a matching ID alone. Run on the recovery
host, using a read-only MongoDB credential for the current FilmBot database.
"""
from __future__ import annotations
import argparse
from collections import Counter
from getpass import getpass
import json
import os
from pathlib import Path
import sqlite3

def quoted(s):
    return '"'+s.replace('"','""')+'"'

def choose_table(db,requested=None):
    candidates=[]
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        cols={r[1] for r in db.execute("PRAGMA table_info("+quoted(name)+")")}
        if "file_unique_id" in cols:candidates.append(name)
    if requested in candidates:return requested
    if requested is None and len(candidates)==1:return candidates[0]
    raise ValueError("Specify --table from: "+", ".join(candidates))

def classify(row):
    if row is None:return "not_in_current_catalogue"
    state=row.get("source_state")
    if state=="verified":return "last_source_verified"
    if state in ("missing","mismatch"):
        return "broken_source_saved_id" if row.get("tg_file_id") else "broken_source_no_saved_id"
    return "source_unverified"

def compare(db,table,collection,batch=500):
    q="SELECT DISTINCT file_unique_id FROM "+quoted(table)+" WHERE file_unique_id IS NOT NULL AND length(file_unique_id)>0 ORDER BY file_unique_id"
    cursor=db.execute(q)
    counts=Counter()
    while True:
        keys=[str(r[0]) for r in cursor.fetchmany(batch)]
        if not keys:break
        # Return only source state and whether a reusable reference exists; never print IDs.
        rows={r["_id"]:r for r in collection.find({"_id":{"$in":keys}},{"_id":1,"source_state":1,"tg_file_id":1})}
        counts.update(classify(rows.get(uid)) for uid in keys)
    return dict(counts)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite",type=Path)
    parser.add_argument("--table")
    parser.add_argument("--db",default="moviebot")
    parser.add_argument("--batch",type=int,default=500)
    args=parser.parse_args()
    if not 1<=args.batch<=1000:parser.error("--batch must be 1..1000")
    if not args.sqlite.is_file():parser.error("SQLite export not found")
    uri=os.environ.get("FILM_MONGO_URI") or getpass("Current FilmBot read-only MongoDB URI: ")
    from pymongo import MongoClient
    with sqlite3.connect(args.sqlite.resolve().as_uri()+"?mode=ro",uri=True) as db, MongoClient(uri,serverSelectionTimeoutMS=20000) as client:
        db.execute("PRAGMA query_only=ON")
        table=choose_table(db,args.table)
        results=compare(db,table,client[args.db]["files"],args.batch)
    print(json.dumps({"old_unique_ids_compared":sum(results.values()),"counts":results,
                      "note":"Last verified is historical evidence only. No transfer skipped or checkpoint modified."},indent=2))

if __name__=="__main__":main()
