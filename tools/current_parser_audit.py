"""Bounded FilmBot live parsing review. Reads only; never creates repair plans."""
from __future__ import annotations
import importlib.util,json,os,re,sys,time
from collections import Counter,defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from parse import parse_filename,parse_best,strip_audited_prefix,VIDEO_EXTS,SUB_EXTS,is_junk
from film_repair import PREFIX_TITLE_QUERY,proposed_prefix_move,same_identity
from index import film_id
from normalize import normalize

TITLE_FIELDS={"t":1,"y":1,"n":1,"locked":1,"ts":1}
FILE_FIELDS={"f":1,"n":1,"x":1,"cap":1,"z":1,"c":1,"m":1}
RECENT_LIMIT=1200
PREFIX_LIMIT=1200
RANDOM_LIMIT=1000
SAMPLE_PER_TITLE=3
MAX_GROUPS=100
MAX_GROUP_FILES=30
MAX_TARGETS=300
EXAMPLE_LIMIT=24
# The handle boundary must be explicit; an underscore alone is not a boundary.
HANDLE=re.compile(r"^[\s_|]*@([A-Za-z0-9_]{2,45})(?=[\s.\-:|])[\s._\-:|]+")
CUE=re.compile(r"(?i)(?<![A-Za-z0-9])(?:19\d{2}|20\d{2}|\d{3,4}p|4k|x26[45]|hevc|bluray|hdrip|dvdrip|web[ ._-]?(?:dl|rip))(?![A-Za-z0-9])")
EXTRA_PREFIX=r"^(?:join(?: our)? channel|downloaded from|uploaded by|powered by|www |t me |https? |(?:360|480|720|1080|2160)p |www[.])"
SUSPECT={"$or":[{"t":{"$regex":PREFIX_TITLE_QUERY,"$options":"i"}},{"t":{"$regex":EXTRA_PREFIX,"$options":"i"}}]}

def load_production(path):
    spec=importlib.util.spec_from_file_location("deployed_parse_audit",path)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def equal(p,s):
    return normalize(p.title)==normalize(s.get("t")) and p.year==s.get("y")

def proposal_for_handle(s,d,opts):
    """Explicit prefix + exact title/year suffix, never a permission to strip."""
    raw=d.get("n") or ""
    m=HANDLE.match(raw)
    if not m or not CUE.search(raw[m.end():]) or strip_audited_prefix(raw)!=raw:
        return None
    if str(d.get("x") or "").lower() not in VIDEO_EXTS or s.get("locked"):
        return None
    p=parse_filename(raw[m.end():],**opts)
    if p.kind!="movie" or not p.year or p.year!=s.get("y") or is_junk(p.title) or (p.ext or "").lower() not in VIDEO_EXTS:
        return None
    if normalize(s.get("t"))!=normalize(m[1]+" "+p.title):return None
    if film_id(normalize(p.title),p.year)==s["_id"]:return None
    return m[1].casefold(),p.title,p.year,film_id(normalize(p.title),p.year)

def get_titles(db,query,limit):
    return list(db.films.find(query,TITLE_FIELDS,max_time_ms=30000).sort("ts",-1).limit(limit))

def samples_for(db,rows,limit=SAMPLE_PER_TITLE):
    """Indexed film-ID lookup with per-group cap; no unbounded files scan."""
    for start in range(0,len(rows),80):
        ids=[s["_id"] for s in rows[start:start+80]]
        pipe=[{"$match":{"_id":{"$in":ids}}},{"$project":TITLE_FIELDS},
              {"$lookup":{"from":"files","localField":"_id","foreignField":"f",
                 "pipeline":[{"$limit":limit},{"$project":FILE_FIELDS}],"as":"samples"}}]
        for s in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=80):
            for d in s.pop("samples",[]):yield s,d

def video_target_evidence(s,docs,title,year):
    if not same_identity(s,title,year) or s.get("locked") or not s.get("n"):return False
    return any(str(d.get("x") or "").lower() in VIDEO_EXTS and
               (p:=parse_filename(d.get("n") or "")).kind=="movie" and p.year==year and normalize(p.title)==normalize(title)
               for d in docs)

def audit(db,prod):
    cfg=db.settings.find_one({"_id":"main"},{"custom_promos":1,"parser_rules":1,"index_series":1}) or {}
    opts={"promos":cfg.get("custom_promos") or [],"rules":cfg.get("parser_rules")}
    recent=get_titles(db,{"n":{"$gt":0},"ts":{"$type":"number"}},RECENT_LIMIT)
    targeted=get_titles(db,{"n":{"$gt":0},**SUSPECT},PREFIX_LIMIT)
    # Random files are a separate, bounded sample; sampler is the first stage.
    random=list(db.files.aggregate([{"$sample":{"size":RANDOM_LIMIT}},{"$project":FILE_FIELDS}],maxTimeMS=30000))
    random_ids=list({d.get("f") for d in random if d.get("f")})
    random_titles={}
    for start in range(0,len(random_ids),200):
        for s in db.films.find({"_id":{"$in":random_ids[start:start+200]}},TITLE_FIELDS,max_time_ms=30000):random_titles[s["_id"]]=s
    counters=defaultdict(Counter);seen=set();known_sources={};unknown=[];examples=[];review_titles=set()
    all_counts=Counter()
    def example(reason,s,p):
        if len(examples)>=EXAMPLE_LIMIT or (reason,s["_id"]) in review_titles:return
        review_titles.add((reason,s["_id"]))
        examples.append({"reason":reason,"stored_title":str(s.get("t") or "")[:100],"stored_year":s.get("y"),"parsed_title":str(p.title or "")[:100],"parsed_year":p.year})
    def check(cohort,s,d):
        counts=counters[cohort];counts["files_sampled"]+=1
        if not s:
            counts["orphan_files"]+=1
            return
        sid=s["_id"];raw=d.get("n") or "";ext=str(d.get("x") or "").lower()
        a=prod.parse_best(raw,d.get("cap"),**opts);b=parse_best(raw,d.get("cap"),**opts)
        marks=Counter()
        marks["deployed_parser_matches_stored" if equal(a,s) else "deployed_title_or_year_diff"]+=1
        marks["draft_parser_matches_stored" if equal(b,s) else "draft_title_or_year_diff"]+=1
        if normalize(a.title)!=normalize(b.title) or a.year!=b.year or a.kind!=b.kind:marks["draft_changes_parse"]+=1
        if b.kind=="series":marks["series_like_filename"]+=1
        if is_junk(b.title) or not normalize(b.title):marks["unreadable_title"]+=1
        if ext not in VIDEO_EXTS|SUB_EXTS:marks["nonmedia_or_unknown_extension"]+=1
        if b.year!=s.get("y"):marks["draft_year_diff"]+=1
        if s.get("locked"):marks["locked_files"]+=1
        cleaned=strip_audited_prefix(raw)
        bp=parse_filename(raw,**opts)
        if cleaned!=raw and normalize(bp.title)!=normalize(s.get("t")):
            marks["known_prefix_title_diff"]+=1
            known_sources[sid]=s
            if equal(a,s) and not equal(b,s):marks["current_parser_retains_prefix_draft_changes"]+=1
            if cohort=="recent":example("known_prefix_recent",s,bp)
        elif normalize(b.title)!=normalize(s.get("t")) and b.kind=="movie" and not is_junk(b.title):
            marks["other_title_difference"]+=1
            if cohort=="recent":example("other_title_difference",s,b)
        u=proposal_for_handle(s,d,opts)
        if u and d["_id"] not in seen:
            unknown.append((sid,u))
            marks["unknown_handle_candidate"]+=1
        counts.update(marks)
        if d["_id"] not in seen:
            seen.add(d["_id"]);all_counts.update(marks);all_counts["unique_files_sampled"]+=1
    for cohort,rows in (("recent",recent),("suspect_prefix",targeted)):
        counters[cohort]["identities_selected"]=len(rows)
        for s,d in samples_for(db,rows):check(cohort,s,d)
    counters["random"]["identities_selected"]=len(random_ids)
    for d in random:check("random",random_titles.get(d.get("f")),d)
    # Fresh, complete bounded source groups and independently dated target video.
    group_counts=Counter();potential=[];held=Counter()
    for s in sorted(known_sources.values(),key=lambda x:float(x.get("ts") or 0),reverse=True)[:MAX_GROUPS]:
        group_counts["groups_checked"]+=1
        if s.get("locked") or not 0<int(s.get("n") or 0)<=MAX_GROUP_FILES:
            held["locked_or_group_size"]+=1;continue
        docs=list(db.files.find({"f":s["_id"]},FILE_FIELDS,max_time_ms=30000).limit(MAX_GROUP_FILES+1))
        if len(docs)!=s.get("n"):held["incomplete_or_changed_group"]+=1;continue
        actions=[];reasons=[]
        for d in docs:
            a,why=proposed_prefix_move(s,d,cfg)
            if a:actions.append(a)
            else:reasons.append(why)
        if len(actions)!=len(docs):
            held.update(set(reasons));continue
        if len({a["target"] for a in actions})!=1:held["multiple_destinations"]+=1;continue
        a=actions[0]
        potential.append((a["target"],a["title"],a["year"],len(docs)))
    def lookup_targets(ids):
        out={}
        for start in range(0,len(ids),80):
            pipe=[{"$match":{"_id":{"$in":ids[start:start+80]}}},{"$project":TITLE_FIELDS},
                  {"$lookup":{"from":"files","localField":"_id","foreignField":"f",
                    "pipeline":[{"$match":{"x":{"$in":sorted(VIDEO_EXTS|{x.upper() for x in VIDEO_EXTS})}}},{"$limit":24},{"$project":{"n":1,"x":1}}],"as":"samples"}}]
            for row in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=80):out[row["_id"]]=row
        return out
    target_ids=list(dict.fromkeys([r[0] for r in potential]+[u[3] for _,u in unknown]))[:MAX_TARGETS]
    targets=lookup_targets(target_ids)
    for tid,title,year,n in potential:
        t=targets.get(tid) or {}
        if video_target_evidence(t,t.get("samples",[]),title,year):
            group_counts["groups_with_complete_current_evidence"]+=1;group_counts["files_with_complete_current_evidence"]+=n
        else:held["no_independent_dated_destination"]+=1
    families=defaultdict(lambda:{"candidate_files":0,"identities":set(),"independent_target_identities":set(),"examples":[]})
    for sid,(handle,title,year,tid) in unknown:
        f=families[handle];f["candidate_files"]+=1;f["identities"].add(sid)
        t=targets.get(tid) or {}
        if video_target_evidence(t,t.get("samples",[]),title,year):
            f["independent_target_identities"].add(sid)
            if len(f["examples"])<3:f["examples"].append({"title":title,"year":year})
    family_report=[{"handle":h,"candidate_files":f["candidate_files"],"identities":len(f["identities"]),"independent_target_identities":len(f["independent_target_identities"]),"examples":f["examples"]} for h,f in families.items()]
    family_report.sort(key=lambda f:(-f["independent_target_identities"],-f["identities"],f["handle"]))
    now=time.time();recent_times=[float(s["ts"]) for s in recent if type(s.get("ts")) in (int,float) and s["ts"]>0]
    return {"catalogue_writes":0,"telegram_posts":0,"sample_limits":{"recent_identities":RECENT_LIMIT,"suspect_identities":PREFIX_LIMIT,"random_files":RANDOM_LIMIT,"files_per_identity":SAMPLE_PER_TITLE,"group_limit":MAX_GROUPS,"group_file_limit":MAX_GROUP_FILES},
            "recent_title_age_hours":{"newest":round((now-max(recent_times))/3600,2),"oldest":round((now-min(recent_times))/3600,2)} if recent_times else {},
            "cohorts":{k:dict(v) for k,v in counters.items()},"unique_file_observations":dict(all_counts),"known_prefix_groups":dict(group_counts),"known_prefix_group_holds":dict(held),
            "unknown_handle_families":family_report[:30],"unknown_handle_family_count":len(family_report),"examples":examples,"series_indexing_enabled":bool(cfg.get("index_series"))}

def main():
    from pymongo import MongoClient
    try:
        prod=load_production(os.environ["PRODUCTION_PARSE_PATH"])
        with MongoClient(os.environ["FILM_MONGO_URI"],serverSelectionTimeoutMS=15000,socketTimeoutMS=60000) as c:
            result=audit(c[os.environ.get("FILM_DB") or "moviebot"],prod)
        print("FILM_LIVE_PARSE_AUDIT",json.dumps(result,ensure_ascii=False),flush=True)
    except Exception as e:
        print("Film live audit stopped:",type(e).__name__,flush=True)
        raise SystemExit(1)
if __name__=="__main__":main()
