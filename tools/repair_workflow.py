"""Submit and observe a durable repair request. Writes mailbox only; never files/films."""
from __future__ import annotations
import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from repair_jobs import (MAILBOX,TERMINAL,QUEUE_TTL,STALE_SECONDS,REQUEST,
                         SCOPES,ACTIONS,TOKEN,validate,engine_version,plan_summary)

def view(db):
    row=db.settings.find_one({"_id":MAILBOX})
    job={k:row[k] for k in ("request","action","scope","status","created","started","heartbeat",
        "finished","expires","stop_requested","note") if k in row} if row else None
    plan=plan_summary(db.settings.find_one({"_id":"film-v6-repair"}))
    return {"job":job,"plan":plan}

def review(db,token,page):
    if not TOKEN.fullmatch(token or "") or not 1<=page<=200000:
        raise ValueError("Review requires the exact token and a valid page number")
    plan=db.settings.find_one({"_id":"film-v6-repair","token":token})
    if not plan or plan.get("status") not in ("preview","complete","paused","applying"):
        raise ValueError("No matching reviewable plan")
    rows=[]
    count=plan.get("group_count",len(plan.get("groups",[])))
    for seq in range((page-1)*10,min(page*10,count)):
        group=plan["groups"][seq] if "groups" in plan else (db.settings.find_one(
            {"_id":f"film-v6-plan:{token}:{seq:09d}"}) or {}).get("group")
        if not group:
            raise ValueError("Plan group missing; do not apply")
        targets={}
        for a in group.get("actions",[]):
            key=(a["title"],a.get("year"))
            targets[key]=targets.get(key,0)+1
        source=group.get("source") or {}
        rows.append({"group":seq+1,"source":source.get("t","Unreadable skip"),"source_year":source.get("y"),
            "targets":[{"title":t,"year":y,"files":n} for (t,y),n in targets.items()]})
    return {"plan":plan_summary(plan),"page":page,"groups":rows}

def submit(db,action,scope,token,now=None,request_id=None,sources=None):
    from pymongo.errors import DuplicateKeyError
    validate(action,scope,token,sources)
    now=int(time.time()) if now is None else now
    request=request_id or uuid.uuid4().hex
    if not REQUEST.fullmatch(request):
        raise ValueError("Invalid request ID")
    if request_id:
        # A push-triggered job must never be re-executed on an Actions rerun.
        try:
            db.settings.insert_one({"_id":"film-repair-dispatch:"+request,"created":now})
        except DuplicateKeyError:
            raise ValueError("This committed repair request was already submitted; use status or a new request") from None
    doc={"_id":MAILBOX,"request":request,"action":action,"scope":scope,"token":token,
        "sources":sources or [],"engine":engine_version(),"status":"queued","created":now,"expires":now+QUEUE_TTL}
    # One slot. A queued job past its deadline was never claimed; a running
    # job is NEVER reclaimed automatically, including after a runner timeout.
    try:
        db.settings.replace_one({"_id":MAILBOX,"$or":[{"status":{"$in":list(TERMINAL)}},
            {"status":"queued","expires":{"$lte":now}}]},doc,upsert=True)
    except DuplicateKeyError:
        raise ValueError("A repair request is already queued or running; inspect status first") from None
    return request

def control(db,action,request,now=None):
    if not REQUEST.fullmatch(request or ""):
        raise ValueError("Use the exact workflow request ID shown by status")
    now=int(time.time()) if now is None else now
    if action=="stop":
        result=db.settings.update_one({"_id":MAILBOX,"request":request,"status":"queued"},
            {"$set":{"status":"interrupted","note":"Queued request cancelled","finished":now}})
        if not result.modified_count:
            result=db.settings.update_one({"_id":MAILBOX,"request":request,"status":"running"},
                {"$set":{"stop_requested":True}})
    else:
        # Explicit operator recovery only after checking the old bot process
        # is stopped. No catalogue edits and no automatic replay.
        result=db.settings.update_one({"_id":MAILBOX,"request":request,"status":"running",
            "heartbeat":{"$lt":now-STALE_SECONDS}},
            {"$set":{"status":"interrupted","finished":now,
                     "note":"Operator released stale mailbox; inspect journal and resume explicitly"}})
    if not result.matched_count:
        raise ValueError("Request not in the required state (release requires a stale heartbeat)")

def committed_request(path,commit):
    if not isinstance(commit,str) or len(commit)!=40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("A committed request needs its exact Git commit SHA")
    raw=Path(path).read_bytes()
    if len(raw)>8192:
        raise ValueError("Committed request is too large")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or set(obj)-{"action","scope","token","sources"}:
        raise ValueError("Invalid committed request fields")
    action=obj.get("action")
    scope=obj.get("scope","all")
    token=obj.get("token","")
    sources=obj.get("sources",[])
    if not all(isinstance(v,str) for v in (action,scope,token)):
        raise ValueError("Invalid committed request values")
    validate(action,scope,token,sources)
    return action,scope,token,commit[:32],sources

def main():
    from pymongo import MongoClient
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--action",choices=(*ACTIONS,"status","review","stop","release-stale"))
    p.add_argument("--scope",default="all",choices=SCOPES)
    p.add_argument("--token",default="")
    p.add_argument("--sources",default="",help="Comma-separated exact source IDs for identity-evidence preview")
    p.add_argument("--request",default="")
    p.add_argument("--page",type=int,default=1)
    p.add_argument("--committed-request")
    p.add_argument("--commit")
    args=p.parse_args()
    request_id=None
    if args.committed_request:
        if args.action:
            raise ValueError("Specify either a committed request or a manual action")
        args.action,args.scope,args.token,request_id,args.sources=committed_request(args.committed_request,args.commit)
    elif not args.action:
        raise ValueError("A repair action is required")
    else:
        args.sources=[x.strip() for x in args.sources.split(",")] if args.sources else []
    uri=os.environ.get("FILM_REPAIR_MONGO_URI")
    name=os.environ.get("FILM_DB") or "moviebot"
    if not uri:
        raise ValueError("FILM_REPAIR_MONGO_URI secret is required")
    with MongoClient(uri,serverSelectionTimeoutMS=20000) as client:
        db=client[name]
        if args.action=="status":
            print(json.dumps(view(db),indent=2));return 0
        if args.action=="review":
            print(json.dumps(review(db,args.token,args.page),indent=2));return 0
        if args.action in ("stop","release-stale"):
            control(db,args.action,args.request)
            print(json.dumps(view(db),indent=2));return 0
        request=submit(db,args.action,args.scope,args.token,request_id=request_id,sources=args.sources)
        print("Repair request:",request,flush=True)
        deadline=time.monotonic()+720
        last=None
        while time.monotonic()<deadline:
            row=db.settings.find_one({"_id":MAILBOX,"request":request},{"status":1,"note":1,"plan":1})
            if not row:
                raise ValueError("Mailbox request was replaced; inspect status")
            status=row["status"]
            if status!=last:
                print("Status:",status,flush=True);last=status
            if status in TERMINAL:
                print(json.dumps(view(db),indent=2),flush=True)
                return 0 if status=="complete" else 1
            if status=="queued" and time.monotonic()>deadline-100:
                db.settings.update_one({"_id":MAILBOX,"request":request,"status":"queued",
                     "expires":{"$lte":int(time.time())}},
                    {"$set":{"status":"expired","note":"Bot was not available within queue window"}})
            time.sleep(15)
        print("Wait window ended; a running repair continues in FilmBot. Use status, not resubmit.",flush=True)
        print(json.dumps(view(db),indent=2),flush=True)
        return 0

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except ValueError as e:
        print(str(e),file=sys.stderr)
        raise SystemExit(1)
    except Exception as e:
        # Avoid logging a connection URI or credentials from a driver error.
        print("Workflow error:",type(e).__name__, "code:",getattr(e,"code",None),file=sys.stderr)
        raise SystemExit(1)
