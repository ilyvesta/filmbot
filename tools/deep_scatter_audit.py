"""Read-only stratified catalogue audit. No write or Telegram operation."""
from __future__ import annotations
import importlib.util,json,os,random,re,sys,time
from collections import Counter,defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from parse import parse_filename,parse_best,strip_audited_prefix,VIDEO_EXTS,SUB_EXTS,is_junk,caption_evidence
from film_repair import PREFIX_TITLE_QUERY,proposed_prefix_move,same_identity
from film_rules import reviewed_year_alias
from index import film_id
from normalize import normalize

TITLE_FIELDS={"t":1,"y":1,"n":1,"locked":1,"ts":1}
FILE_FIELDS={"f":1,"n":1,"x":1,"cap":1,"z":1,"c":1,"m":1}
AGE_LIMIT=105
JUMP_LIMIT=20
RANDOM_LIMIT=2600
SUSPECT_LIMIT=240
PER_TITLE=2
MAX_TARGETS=900
MAX_GROUPS=72
MAX_GROUP_FILES=30
CUE=re.compile(r"(?i)(?<![A-Za-z0-9])(?:19\d{2}|20\d{2}|21\d{2}|18\d{2}|[0-9]{3,4}p|4k|x26[45]|hevc|bluray|hdrip|dvdrip|brrip|web[ ._-]?(?:dl|rip))(?![A-Za-z0-9])")
EXPLICIT=re.compile(r"^[\s_|]*@([\w]{2,45})(?=[\s.\-:|])[\s._\-:|]+")
DOMAIN_PROBE=re.compile(r"(?i)^\s*(www[._][a-z0-9][a-z0-9-]{1,29}[._][a-z]{2,12})(?=[\s._:|+-])[\s._:|+-]+")
HEADER_PROBE=re.compile(r"(?i)^\s*((?:telegram|tg|channel)[\s._:|+-]+@[\w]{2,40})(?=[\s.\-:|])[\s._\-:|]+")
BRAND_DASH=re.compile(r"(?i)^\s*([a-z][a-z0-9_. ]{2,32})\s+[-–—|:]\s+")
TAG_HEAD=re.compile(r"^[\s_|]*@")
BRACKET=re.compile(r"^\s*[\[(]([A-Za-z][A-Za-z0-9_. -]{1,34})[\])][\s._\-:|]*")
TOKEN=re.compile(r"([A-Za-z0-9]{1,28})([._]+)")
BARE_HINT=re.compile(r"(?i)(?:movie[sz]?|films?|cinema|cine|link[sz]+|rockers|channel|tamilmv|telegram|upload|release|team|club|world|media|flix|hub|zone|hevc|x265|infotainment)")
STOP={"a","an","the","in","on","of","and","to","my","your","his","her","our","i","it","we","me","you","no","yes","one","two","three","new","old","love","life","last","first","day","night","movie","film","world","part","chapter","episode","season","hd","4k","web","bluray","english","tamil","hindi","telugu","malayalam","kannada","french","spanish","italian","japanese","chinese","korean"}
def load_production(path):
    spec=importlib.util.spec_from_file_location("deployed_parse_jump",path)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def same(p,s):
    return normalize(p.title)==normalize(s.get("t")) and p.year==s.get("y")

def candidates(s,d,opts):
    """Propose only; title suffix existence never by itself proves a promo."""
    raw=d.get("n") or ""
    if not raw or s.get("locked") or str(d.get("x") or "").lower() not in VIDEO_EXTS or strip_audited_prefix(raw)!=raw:
        return []
    if not s.get("y"):return []
    prefixes=[]
    for kind,pattern in (("encoded_domain",DOMAIN_PROBE),("tagged_header",HEADER_PROBE),("named_dash",BRAND_DASH)):
        m=pattern.match(raw)
        if m and (kind!="named_dash" or BARE_HINT.search(m[1])):
            prefixes.append((kind,m[1].casefold(),m.end()))
    e=EXPLICIT.match(raw)
    if e:
        prefixes.append(("at_explicit",e[1].casefold(),e.end()))
    tag=TAG_HEAD.match(raw)
    if tag:
        # Underscores alone are ambiguous. Probe only a bounded number of
        # split points; promotion needs independent cross-title evidence.
        tail=raw[tag.end():]
        for boundary in list(re.finditer(r"_+",tail))[:4]:
            h=tail[:boundary.start()]
            if re.fullmatch(r"[\w]{2,40}",h) and h.casefold() not in STOP:
                prefixes.append(("at_underscore",h.casefold(),tag.end()+boundary.end()))
    else:
        m=BRACKET.match(raw)
        if m and m[1].casefold() not in STOP:
            prefixes.append(("bracket",m[1].casefold(),m.end()))
        pos=0; words=[]
        for _ in range(3):
            m=TOKEN.match(raw,pos)
            if not m:break
            words.append(m[1]);pos=m.end()
            h=raw[:m.start(2)]
            # Bare words remain review-only. Require an unusual compact label
            # or a source-related word, not every capitalized movie title.
            if normalize(h) not in STOP and (BARE_HINT.search(h) or (len(words)==1 and 2<=len(h)<=6 and h.isupper())):
                prefixes.append(("bare_delimited",h.casefold(),pos))
    out=[]; seen=set()
    for kind,h,end in prefixes:
        rest=raw[end:]
        if not CUE.search(rest):continue
        p=parse_filename(rest,**opts)
        if (p.kind!="movie" or p.year!=s.get("y") or not p.year or is_junk(p.title)
                or (p.ext or "").lower() not in VIDEO_EXTS or normalize(s.get("t"))!=normalize(h+" "+p.title)):
            continue
        tid=film_id(normalize(p.title),p.year)
        if tid==s["_id"] or (h,tid) in seen:continue
        seen.add((h,tid))
        out.append((kind,h,p.title,p.year,tid))
    return out[:4]

def lookup_titles(db,query,sort,limit):
    return list(db.films.find(query,TITLE_FIELDS,max_time_ms=30000).sort(sort).limit(limit))

def samples_for(db,rows,limit=PER_TITLE):
    """Bounded opposite-edge sample within each small group, natural sample for large groups."""
    for start in range(0,len(rows),80):
        block=rows[start:start+80]
        for small in (True,False):
            ids=[s["_id"] for s in block if (0<int(s.get("n") or 0)<=300)==small]
            if not ids:continue
            pipe=[{"$match":{"_id":{"$in":ids}}},{"$project":TITLE_FIELDS}]
            if small:
                for direction,field in ((1,"first"),(-1,"last")):
                    pipe.append({"$lookup":{"from":"files","localField":"_id","foreignField":"f",
                       "pipeline":[{"$sort":{"_id":direction}},{"$limit":1},{"$project":FILE_FIELDS}],"as":field}})
                pipe.append({"$set":{"samples":{"$concatArrays":["$first","$last"]}}})
                pipe.append({"$unset":["first","last"]})
            else:
                pipe.append({"$lookup":{"from":"files","localField":"_id","foreignField":"f",
                    "pipeline":[{"$limit":limit},{"$project":FILE_FIELDS}],"as":"samples"}})
            for s in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=80):
                seen=set()
                for d in s.pop("samples",[]):
                    if d["_id"] not in seen:
                        seen.add(d["_id"]);yield s,d

def independent(t,docs,title,year):
    if not same_identity(t,title,year) or t.get("locked") or not t.get("n"):return False
    return any(str(d.get("x") or "").lower() in VIDEO_EXTS and
               (p:=parse_filename(d.get("n") or "")).kind=="movie" and p.year==year and normalize(p.title)==normalize(title)
               for d in docs)

def lookup_targets(db,ids):
    out={}
    for start in range(0,len(ids),80):
        pipe=[{"$match":{"_id":{"$in":ids[start:start+80]}}},{"$project":TITLE_FIELDS},
              {"$lookup":{"from":"files","localField":"_id","foreignField":"f",
                "pipeline":[{"$match":{"x":{"$in":sorted(VIDEO_EXTS|{x.upper() for x in VIDEO_EXTS})}}},
                            {"$limit":12},{"$project":{"n":1,"x":1}}],"as":"samples"}}]
        for row in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=80):out[row["_id"]]=row
    return out

def audit(db,prod):
    rng=random.Random(26122689)
    cfg=db.settings.find_one({"_id":"main"},{"custom_promos":1,"parser_rules":1,"index_series":1}) or {}
    opts={"promos":cfg.get("custom_promos") or [],"rules":cfg.get("parser_rules")}
    now=time.time();cohorts=[]
    hexes="0123456789abcdef"
    # Eight separated subranges in every leading hex bucket, independently offset.
    for bucket in hexes:
        for pair in range(8):
            second=hexes[2*pair+rng.randrange(2)]
            prefix=bucket+second
            start=prefix+rng.choice("123456789abc")+''.join(rng.choice(hexes) for _ in range(7))
            rows=lookup_titles(db,{"_id":{"$gte":start,"$lt":prefix+"g"},"n":{"$gt":0}},[("_id",1)],JUMP_LIMIT)
            cohorts.append(("hash_"+prefix,rows))
    for low,high in ((0,1),(1,3),(3,7),(7,14),(14,30),(30,60),(60,90),(90,None)):
        interval={"$type":"number","$lte":now-low*86400}
        if high is not None:interval["$gt"]=now-high*86400
        rows=lookup_titles(db,{"n":{"$gt":0},"ts":interval},[("ts",-1)],AGE_LIMIT)
        cohorts.append(("age_days_"+str(low)+"_"+(str(high) if high is not None else "older"),rows))
    for low,high in ((1888,1949),(1950,1969),(1970,1989),(1990,1999),(2000,2009),(2010,2019),(2020,2100),(None,None)):
        anchor=rng.choice("123456789abc")+''.join(rng.choice(hexes) for _ in range(9))
        yr={"$gte":low,"$lte":high} if low is not None else None
        rows=lookup_titles(db,{"n":{"$gt":0},"y":yr,"_id":{"$gte":anchor}},[("_id",1)],90)
        cohorts.append(("release_"+(str(low)+"_"+str(high) if low is not None else "unknown"),rows))
    # Rotate header starting point too; the prior audit started at the lowest ID.
    anchor="8"+''.join(rng.choice(hexes) for _ in range(9))
    suspicious=r"^(?:[|@]|[0-9]{3,4}p |www[ ._]|(?:join|subscribe|telegram|channel|uploaded by|downloaded from|powered by|https?) |\[|[()])"
    for key,query in (("header_high",{"$gte":anchor}),("header_low",{"$lt":anchor})):
        rows=lookup_titles(db,{"n":{"$gt":0},"_id":query,"t":{"$regex":suspicious,"$options":"i"}},[("_id",-1 if key=="header_low" else 1)],SUSPECT_LIMIT)
        cohorts.append((key,rows))
    random_files=list(db.files.aggregate([{"$sample":{"size":RANDOM_LIMIT}},{"$project":FILE_FIELDS}],maxTimeMS=30000))
    random_ids=list({d["f"] for d in random_files if d.get("f")})
    random_titles={}
    for start in range(0,len(random_ids),200):
        for row in db.films.find({"_id":{"$in":random_ids[start:start+200]}},TITLE_FIELDS,max_time_ms=30000):random_titles[row["_id"]]=row
    counts=defaultdict(Counter); total=Counter(); seen=set(); known={}; families=defaultdict(list); other=[];examples=defaultdict(list); exseen=set()
    def example(reason,s,p,cohort):
        k=(reason,s["_id"])
        if k in exseen or len(examples[reason])>=16:return
        exseen.add(k)
        examples[reason].append({"stored":str(s.get("t") or "")[:100],"year":s.get("y"),"parsed":str(p.title or "")[:100],"parsed_year":p.year,"cohort":cohort})
    def check(cohort,s,d):
        counts[cohort]["sampled_files"]+=1
        if not s:
            counts[cohort]["orphan"]+=1
            return
        first=d["_id"] not in seen
        marks=Counter()
        raw=d.get("n") or ""; ext=str(d.get("x") or "").lower()
        a=prod.parse_best(raw,d.get("cap"),**opts); b=parse_best(raw,d.get("cap"),**opts); bp=parse_filename(raw,**opts)
        if not same(a,s):marks["deployed_diff"]+=1
        if not same(b,s):marks["draft_diff"]+=1
        if (normalize(a.title),a.year,a.kind)!=(normalize(b.title),b.year,b.kind):marks["draft_changed_parse"]+=1
        if b.kind=="series":marks["series_like"]+=1;example("series_like",s,b,cohort)
        if not normalize(b.title) or is_junk(b.title):marks["unreadable"]+=1;example("unreadable",s,b,cohort)
        if ext not in VIDEO_EXTS|SUB_EXTS:marks["unrecognized_extension"]+=1;example("unrecognized_extension",s,b,cohort)
        if b.year!=s.get("y"):marks["year_difference"]+=1;example("year_difference",s,b,cohort)
        if d.get("cap"):
            lines=caption_evidence(d["cap"]).splitlines()
            if lines:
                cp=parse_filename(re.sub(r"(?i)^(?:movie(?: name| title)?|film(?: name| title)?|title|filename)\s*:\s*","",lines[0]),**opts)
                if cp.year and bp.year and cp.kind=="movie" and bp.kind=="movie" and not is_junk(cp.title) and (normalize(cp.title)!=normalize(bp.title) or cp.year!=bp.year):
                    marks["explicit_caption_diff"]+=1;example("explicit_caption_diff",s,cp,cohort)
        if strip_audited_prefix(raw)!=raw and normalize(bp.title)!=normalize(s.get("t")):
            marks["known_prefix_difference"]+=1
            if same(a,s) and not same(b,s):marks["pending_fix_prevents"]+=1
            if first:known[s["_id"]]=s
        elif normalize(b.title)!=normalize(s.get("t")) and b.kind=="movie" and not is_junk(b.title):
            marks["other_title_difference"]+=1;example("other_title_difference",s,b,cohort)
            if first and not s.get("locked") and b.year and b.year==s.get("y") and ext in VIDEO_EXTS:
                target=film_id(normalize(b.title),b.year)
                if target!=s["_id"]:other.append((s["_id"],target,b.title,b.year))
        probes=candidates(s,d,opts)
        if probes:
            marks["unrecognised_prefix_candidate"]+=1
            if first:
                for kind,h,t,y,dest in probes:families[(kind,h)].append((s["_id"],t,y,dest,d["_id"]))
        counts[cohort].update(marks)
        if first:
            seen.add(d["_id"]);total.update(marks);total["unique_files"]+=1
    membership=defaultdict(list); selected={}
    for cohort,rows in cohorts:
        counts[cohort]["identities_selected"]=len(rows)
        for s in rows:
            membership[s["_id"]].append(cohort);selected[s["_id"]]=s
    # Fetch sampled identities together, avoiding 128 separate file-lookup jobs.
    for s,d in samples_for(db,list(selected.values())):
        for cohort in membership[s["_id"]]:check(cohort,s,d)
    counts["random_files"]["identities_selected"]=len(random_ids)
    channels=set(); captioned=0; hist=Counter()
    for d in random_files:
        if d.get("c") is not None:channels.add(d["c"])
        hist[str(d.get("x") or "").lower() or "unknown"]+=1
        check("random_files",random_titles.get(d.get("f")),d)
        if d.get("cap"):
            captioned+=1
            check("random_captioned_subset",random_titles.get(d.get("f")),d)

    # Check complete groups across hash order, not just newest identities.
    group_counts=Counter();held=Counter();potential=[]
    known_rows=list(known.values());rng.shuffle(known_rows)
    for s in known_rows[:MAX_GROUPS]:
        group_counts["groups_checked"]+=1
        if s.get("locked") or not 0<int(s.get("n") or 0)<=MAX_GROUP_FILES:
            held["locked_or_large_group"]+=1;continue
        docs=list(db.files.find({"f":s["_id"]},FILE_FIELDS,max_time_ms=30000).limit(MAX_GROUP_FILES+1))
        if len(docs)!=s.get("n"):held["count_changed"]+=1;continue
        results=[proposed_prefix_move(s,d,cfg) for d in docs]
        if any(not a for a,_ in results):
            held.update(set(reason for a,reason in results if not a));continue
        actions=[a for a,_ in results]
        if len({a["target"] for a in actions})!=1:held["disagreeing_targets"]+=1;continue
        a=actions[0];potential.append((a["target"],a["title"],a["year"],len(docs)))

    # Round-robin family candidate target checking: do not let one common
    # uploader monopolize the evidence lookup. Preserve the global bound.
    ordered=sorted(families,key=lambda k:(-len({r[0] for r in families[k]}),k))
    by_family={k:list(dict.fromkeys(r[3] for r in families[k])) for k in ordered}
    pool=list(dict.fromkeys([p[0] for p in potential]+[x[1] for x in other[:100]]))
    present=set(pool)
    for depth in range(20):
        for k in ordered:
            vals=by_family[k]
            if depth<len(vals) and vals[depth] not in present and len(pool)<MAX_TARGETS:
                pool.append(vals[depth]);present.add(vals[depth])
    targets=lookup_targets(db,pool[:MAX_TARGETS])
    def proof(tid,title,year):
        t=targets.get(tid) or {}
        return independent(t,t.get("samples",[]),title,year)
    for tid,title,year,n in potential:
        if proof(tid,title,year):
            group_counts["complete_evidence_groups"]+=1;group_counts["complete_evidence_files"]+=n
        else:held["no_independent_dated_destination"]+=1
    report=[]
    for (kind,h),vals in families.items():
        proven={r[0] for r in vals if proof(r[3],r[1],r[2])}
        distinct_targets={r[3] for r in vals if proof(r[3],r[1],r[2])}
        ex=[]
        for sid,t,y,dest,uid in vals:
            if sid in proven and proof(dest,t,y) and [t,y] not in ex:ex.append([t,y])
        report.append({"kind":kind,"handle":h,"files":len({r[4] for r in vals}),"identities":len({r[0] for r in vals}),"verified":len(proven),"distinct_targets":len(distinct_targets),"examples":ex[:4]})
    report.sort(key=lambda x:(-x["distinct_targets"],-x["verified"],-x["identities"],x["kind"],x["handle"]))
    other_proof=list({(t,y) for _,dest,t,y in other if proof(dest,t,y)})
    age={}
    for k,rows in cohorts:
        if not k.startswith("age_days_"):continue
        t=[float(r["ts"]) for r in rows if type(r.get("ts")) in (int,float)]
        if t:age[k]=[round((time.time()-max(t))/3600,1),round((time.time()-min(t))/3600,1)]
    return {"catalogue_writes":0,"telegram_posts":0,"sampled_identity_count":len({s["_id"] for _,rs in cohorts for s in rs}|set(random_ids)),
            "hash_jumps":128,"random_distinct_source_channels":len(channels),"random_captioned_files":captioned,"random_extension_counts":dict(hist),"age_hours":age,"counts":dict(total),"cohorts":{k:dict(v) for k,v in counts.items()},
            "families":report,"family_count":len(report),"complete_groups":dict(group_counts),"group_holds":dict(held),
            "other_title_with_existing_dated_target_count":len(other_proof),"other_title_with_existing_dated_target_examples":sorted(other_proof)[:20],
            "examples":dict(examples),"target_checks":len(pool[:MAX_TARGETS])}
def main():
    from pymongo import MongoClient
    try:
        prod=load_production(os.environ["PRODUCTION_PARSE_PATH"])
        with MongoClient(os.environ["FILM_MONGO_URI"],serverSelectionTimeoutMS=15000,socketTimeoutMS=60000) as c:
            report=audit(c[os.environ.get("FILM_DB") or "moviebot"],prod)
        print("FILM_SCATTER_AUDIT",json.dumps(report,ensure_ascii=False),flush=True)
    except Exception as e:
        print("Film jump audit stopped:",type(e).__name__,flush=True)
        raise SystemExit(1)
if __name__=="__main__":main()
