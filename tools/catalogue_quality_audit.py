"""Read-only title census + independent, bounded file evidence audit.
No Telegram calls, write commands, persisted plans or reusable file IDs in output.
The title census is a live scan, not an atomic snapshot. File tests are samples.
"""
from __future__ import annotations
import json, os, random, re, sys, time
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from normalize import normalize, core_key
from parse import parse_filename, parse_best, is_junk, VIDEO_EXTS, SUB_EXTS, strip_audited_prefix, caption_evidence
from film_repair import PREFIX_TITLE_QUERY, proposed_prefix_move, proposed_move
from film_identity import read_manifest
from index import film_id

TITLE_FIELDS={"t":1,"y":1,"n":1,"locked":1}
FILE_FIELDS={"f":1,"n":1,"x":1,"cap":1,"z":1,"c":1,"m":1,"r":1,"l":1,"s":1,"k":1}
MAX_TITLES=400_000
FILE_RANDOM=3000
GROUP_LIMIT=30
COHORT_LIMIT=90
TITLE_PAGE=1500
TECH=re.compile(r"(?i)(?:^|\s)(?:\d{3,4}p|x26[45]|h26[45]|hevc|b[dr]rip|hdtv|web[ -]?dl|webrip|bluray|aac|hdrip|dvdrip|dual audio|multi audio)(?:\s|$)")
LANG=re.compile(r"(?i)(?:^|\s)(?:tamil|telugu|malayalam|kannada|hindi|english|french|spanish|japanese|korean|dubbed|subbed|esub)(?:\s|$)")
SERIES=re.compile(r"(?i)(?:^|\s)(?:s\d{1,2}e\d{1,4}|season \d{1,2}|episode \d{1,4}|ep\d{1,4})(?:\s|$)")
EDITION=re.compile(r"(?i)(?:^|\s)(?:extended|director.?s cut|remastered|unrated|uncut|theatrical cut|special edition)(?:\s|$)")
YEAR=re.compile(r"(?:^|\s)(?:18|19|20)\d{2}(?:\s|$)")
SELECTOR=re.compile(PREFIX_TITLE_QUERY,re.I)

def flags(s):
    title=str(s.get("t") or ""); n=s.get("n"); y=s.get("y"); norm=normalize(title)
    out=[]
    if y is None:out.append("undated")
    elif type(y) is not int or not 1888<=y<=2100:out.append("invalid_year")
    if type(n) is not int or n<0:out.append("invalid_count")
    elif n==0:out.append("zero_count")
    if s.get("locked"):out.append("locked")
    if is_junk(title) or not norm:out.append("junk_or_empty_title")
    if TECH.search(norm):out.append("technical_title_marker")
    if LANG.search(norm):out.append("language_title_marker")
    if SERIES.search(norm):out.append("series_title_marker")
    if EDITION.search(norm):out.append("edition_title_marker")
    if YEAR.search(norm):out.append("year_in_title")
    if SELECTOR.search(title):out.append("prefix_selector")
    if norm and s["_id"]!=film_id(norm,y):out.append("identity_key_diff")
    return out

def title_groups(rows):
    # Exact normalised core comparison; distinct years may be genuine remakes.
    groups=defaultdict(list)
    for s in rows:
        if type(s.get("n")) is int and s["n"]>0 and normalize(s.get("t")):
            groups[core_key(normalize(s["t"]))].append(s)
    return groups

def sample_group(rows, rng, cap=COHORT_LIMIT):
    return rng.sample(rows,min(cap,len(rows)))

def identity(p,s):return normalize(p.title)==normalize(s.get("t")) and p.year==s.get("y")

def main_audit(db):
    rng=random.Random(2830147)
    cfg=db.settings.find_one({"_id":"main"},{"custom_promos":1,"parser_rules":1,"index_series":1}) or {}
    opts={"promos":cfg.get("custom_promos") or [],"rules":cfg.get("parser_rules")}
    mappings=read_manifest(); titles={};counts=Counter(); buckets=defaultdict(list); examples=defaultdict(list); file_counts=Counter(); counts_by_cohort={}; groups=Counter(); held=Counter(); candidate_targets={}; group_plans=[]
    # Use a projected _id keyset scan, bounded by a fixed initial high watermark.
    high=db.films.find_one({}, {"_id":1}, sort=[("_id",-1)],max_time_ms=10000)
    end=high["_id"] if high else ""; cursor=None
    while len(titles)<MAX_TITLES:
        query={"_id":{"$lte":end,**({"$gt":cursor} if cursor is not None else {})}}
        batch=list(db.films.find(query,TITLE_FIELDS,max_time_ms=30000).sort("_id",1).limit(min(TITLE_PAGE,MAX_TITLES-len(titles))))
        if not batch:break
        for s in batch:
            titles[s["_id"]]=s;counts["titles_seen"]+=1
            if type(s.get("n")) is int and s["n"]>0:counts["stored_file_sum"]+=s["n"]; counts["positive_count_titles"]+=1
            for k in flags(s):
                counts[k]+=1;buckets[k].append(s)
        cursor=batch[-1]["_id"]
    complete=not end or cursor==end
    duplicate=Counter()
    for rows in title_groups(titles.values()).values():
        if len(rows)<2:continue
        dated=[s for s in rows if type(s.get("y")) is int];undated=[s for s in rows if s.get("y") is None]
        distinct_years={s["y"] for s in dated}
        if undated and dated:
            duplicate["yearless_with_dated_title_groups"]+=1;duplicate["yearless_source_identities"]+=len(undated)
            buckets["yearless_with_dated"].extend(undated)
            if len(distinct_years)==1:duplicate["one_dated_year_groups"]+=1
        if len(distinct_years)>1:
            duplicate["multiple_dated_year_groups"]+=1;buckets["multiple_years"].extend(dated)
        if len(dated)>len(distinct_years):
            duplicate["same_core_same_year_groups"]+=1;buckets["same_year_duplicate"].extend(dated)
    buckets["ordinary_random_titles"]=list(titles.values())
    selected=defaultdict(set)
    for k,v in buckets.items():
        for s in sample_group(v,rng,300 if k=="ordinary_random_titles" else COHORT_LIMIT):selected[s["_id"]].add(k)
    seen=set(); group_rows={}; evaluated={}
    def ex(k,s,p=None):
        if len(examples[k])<12:
            row={"title":str(s.get("t") or "")[:100],"year":s.get("y")}
            if p is not None:row.update(parsed=str(p.title or "")[:100],parsed_year=p.year)
            if row not in examples[k]:examples[k].append(row)
    def observe(s,d):
        uid=d["_id"]
        if uid in evaluated:return evaluated[uid]
        marks=Counter(); evaluated[uid]=marks; seen.add(uid); marks["files_seen"]+=1
        if not s:
            marks["source_not_in_census"]+=1;return marks
        if s.get("locked"):marks["locked_files"]+=1
        raw=str(d.get("n") or ""); ext=str(d.get("x") or "").lower(); p=parse_filename(raw,**opts); best=parse_best(raw,d.get("cap"),**opts)
        if not identity(best,s):marks["title_or_year_diff"]+=1
        if normalize(best.title)!=normalize(s.get("t")):marks["title_diff"]+=1;ex("title_diff",s,best)
        if best.year!=s.get("y"):marks["year_diff"]+=1;ex("year_diff",s,best)
        if best.kind=="series":marks["series_like"]+=1;ex("series_like",s,best)
        if is_junk(best.title):marks["junk_parse"]+=1;ex("junk_parse",s,best)
        if ext in SUB_EXTS:marks["subtitle"]+=1
        if ext not in VIDEO_EXTS|SUB_EXTS:marks["unknown_nonmedia_ext"]+=1;ex("unknown_nonmedia_ext",s)
        if (p.ext or "").lower()!=ext:marks["extension_disagreement"]+=1;ex("extension_disagreement",s)
        if p.languages and set(d.get("l") or [])!=set(p.languages):marks["audio_label_disagreement"]+=1
        if p.resolution and d.get("r")!=p.resolution:marks["resolution_disagreement"]+=1
        if d.get("cap"):
            marks["caption_present"]+=1
            lines=caption_evidence(d["cap"]).splitlines()
            if lines:
                cp=parse_filename(re.sub(r"(?i)^(?:movie(?: name| title)?|film(?: name| title)?|title)\s*:\s*","",lines[0]),**opts)
                if cp.year and p.year and not is_junk(cp.title) and not identity(cp,{"t":p.title,"y":p.year}):marks["dated_caption_disagreement"]+=1;ex("dated_caption_disagreement",s,cp)
        if s.get("locked"):return marks
        prefix,why=proposed_prefix_move(s,d,cfg)
        if prefix:
            marks["strict_prefix_file_candidate"]+=1
            if not SELECTOR.search(str(s.get("t") or "")):marks["prefix_selector_miss"]+=1;ex("prefix_selector_miss",s,p)
        general,_=proposed_move(s,d,cfg,mappings.get(s["_id"]) if s["_id"] in mappings else None)
        if general:marks["general_file_candidate_before_destination_proof"]+=1
        if prefix and not general:marks["strict_prefix_not_general"]+=1
        if not identity(p,s) and strip_audited_prefix(raw)!=raw:marks["known_prefix_mismatch"]+=1
        return marks
    def observe_group(s,docs):
        groups["sampled_groups"]+=1
        if len(docs)>GROUP_LIMIT:groups["large_groups_sampled_only"]+=1;return
        groups["complete_groups"]+=1
        if len(docs)!=s.get("n"):groups["count_diff_candidate"]+=1;return
        if docs and all(str(d.get("x") or "").lower() in SUB_EXTS for d in docs):groups["subtitle_only_groups"]+=1;ex("subtitle_only_groups",s)
        if not docs:groups["empty_groups"]+=1;return
        if s.get("locked"):groups["locked_groups"]+=1;return
        moves=[]
        for d in docs:
            a,why=proposed_prefix_move(s,d,cfg)
            if a:moves.append(a)
        if moves:
            groups["groups_with_prefix_candidates"]+=1
            if len(moves)==len(docs) and len({a["target"] for a in moves})==1:
                a=moves[0];candidate_targets[a["target"]]=a;group_plans.append((s,a,len(moves)))
            else:held["incomplete_or_disagreeing_prefix_group"]+=1
        # Count disagreement across all explicit movie filenames, never infer which one is right.
        identities={(normalize(p.title),p.year) for d in docs if str(d.get("x") or "").lower() in VIDEO_EXTS and (p:=parse_filename(d.get("n") or "",**opts)).kind=="movie" and p.year and not is_junk(p.title)}
        if len(identities)>1:groups["mixed_explicit_identities"]+=1;ex("mixed_explicit_identities",s)
    ids=list(selected)
    # Index-supported bounded per-group lookup; do not scan all large groups.
    for start in range(0,len(ids),60):
        pipe=[{"$match":{"_id":{"$in":ids[start:start+60]}}},{"$project":TITLE_FIELDS},
              {"$lookup":{"from":"files","localField":"_id","foreignField":"f","pipeline":[{"$limit":GROUP_LIMIT+1},{"$project":FILE_FIELDS}],"as":"sample"}}]
        for s in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=60):
            docs=s.pop("sample");group_rows[s["_id"]]=len(docs);observe_group(s,docs)
            # Large groups use just three of the retrieved rows for file-level statistics.
            sample=docs if len(docs)<=GROUP_LIMIT else rng.sample(docs,3)
            for d in sample:
                mark=observe(s,d)
                for k in selected[s["_id"]]:counts_by_cohort.setdefault(k,Counter()).update(mark)
    random_files=list(db.files.aggregate([{"$sample":{"size":FILE_RANDOM}},{"$project":FILE_FIELDS}],maxTimeMS=30000));random_counts=Counter();missing=[]
    for d in random_files:
        s=titles.get(d.get("f"));random_counts.update(observe(s,d))
        if not s:missing.append(d.get("f"))
    missing=list({v for v in missing if v is not None});live={s["_id"] for s in db.films.find({"_id":{"$in":missing}},{"_id":1},max_time_ms=10000)} if missing else set()
    random_counts["missing_source_recheck"]=sum(1 for d in random_files if d.get("f") not in titles and d.get("f") not in live)
    dests={}
    targets=list(candidate_targets)
    for start in range(0,len(targets),60):
        pipe=[{"$match":{"_id":{"$in":targets[start:start+60]}}},{"$project":TITLE_FIELDS},
          {"$lookup":{"from":"files","localField":"_id","foreignField":"f","pipeline":[{"$match":{"x":{"$in":sorted(VIDEO_EXTS|{e.upper() for e in VIDEO_EXTS})}}},{"$limit":24},{"$project":{"n":1,"x":1}}],"as":"samples"}}]
        for row in db.films.aggregate(pipe,maxTimeMS=30000,batchSize=60):dests[row["_id"]]=row
    for s,a,n in group_plans:
        t=dests.get(a["target"])
        if not t or t.get("locked") or not t.get("n") or normalize(t.get("t"))!=normalize(a["title"]) or t.get("y")!=a["year"] or not any((p:=parse_filename(d.get("n") or "")).kind=="movie" and identity(p,{"t":a["title"],"y":a["year"]}) for d in t["samples"]):held["missing_verified_destination"]+=1;continue
        groups["strict_prefix_complete_groups"]+=1;groups["strict_prefix_complete_files"]+=n
        if not SELECTOR.search(s.get("t") or ""):groups["strict_prefix_selector_missed_groups"]+=1;groups["strict_prefix_selector_missed_files"]+=n;ex("strict_prefix_selector_missed_groups",s)
    for marks in evaluated.values():file_counts.update(marks)
    return {"scan_completed_to_initial_high_watermark":complete,"title_census":dict(counts),"duplicate_title_candidates":dict(duplicate),"selected_groups":len(selected),"file_observations":dict(file_counts),"random_file_observations":dict(random_counts),"groups":dict(groups),"group_holds":dict(held),"cohorts":{k:dict(v) for k,v in counts_by_cohort.items()},"examples":dict(examples),"catalogue_writes":0,"telegram_calls":0}

def main():
    from pymongo import MongoClient
    try:
        # Dedicated single-threaded audit, one short-lived connection, same timeouts as prior audits.
        with MongoClient(os.environ["FILM_MONGO_URI"],serverSelectionTimeoutMS=15000,socketTimeoutMS=60000) as client:
            result=main_audit(client[os.environ.get("FILM_DB") or "moviebot"])
        print("FILM_QUALITY_AUDIT",json.dumps(result,ensure_ascii=False),flush=True)
    except Exception as e:
        print("Catalogue quality audit failed:",type(e).__name__,flush=True)
        raise SystemExit(1)
if __name__=="__main__":main()
