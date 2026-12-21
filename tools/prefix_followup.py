"""Read-only targeted evidence review after the prefix repair. No action replay."""
from pathlib import Path
import sys,os,json,re
from collections import Counter,defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pymongo import MongoClient
from film_identity import source_digest
from parse import parse_filename,parse_best,VIDEO_EXTS
from normalize import normalize
from film_repair import proposed_prefix_move, same_identity

FAMILIES={
    'cine_beacon':r'^Cine Beacon(?: |$)',
    'film_corner':r'^Film Corner(?: |$)',
    'mohlk_mg':r'^MOHLK MG(?: |$)',
    'movie_label':r'^movie(?: |$)',
    'radhe_shyam_language':r'^Radhe Shyam (?:Tamil|Telugu|Malayalam|Kannada|Hindi)(?: |$)',
}
def review(db):
    cfg=db.settings.find_one({'_id':'main'},{'custom_promos':1,'parser_rules':1}) or {}
    opts={'promos':cfg.get('custom_promos') or [],'rules':cfg.get('parser_rules')}
    result={}
    for label,pattern in FAMILIES.items():
        rows=list(db.films.find({'t':{'$regex':pattern,'$options':'i'}},{'t':1,'y':1,'n':1,'locked':1},max_time_ms=30000).limit(101))
        examples=[];counts=Counter(identities_sampled=min(len(rows),100))
        for s in rows[:100]:
            files=list(db.files.find({'f':s['_id']},{'n':1,'x':1,'cap':1},max_time_ms=30000).limit(5))
            for d in files:
                counts['files_sampled']+=1
                name=d.get('n') or ''
                p=parse_filename(name,**opts)
                q=parse_best(name,d.get('cap'),**opts)
                if normalize(p.title)!=normalize(s.get('t')) or p.year!=s.get('y'):counts['current_filename_differs']+=1
                if normalize(q.title)!=normalize(p.title) or q.year!=p.year:counts['caption_or_combined_differs']+=1
                if len(examples)<8:
                    examples.append({'stored_title':s.get('t'),'stored_year':s.get('y'),'name':name[:180],'parsed_title':p.title,'parsed_year':p.year,'combined_title':q.title,'combined_year':q.year,'caption_present':bool(d.get('cap')),'video':str(d.get('x') or '').lower() in VIDEO_EXTS})
        if label in ('cine_beacon','film_corner','mohlk_mg'):
            for source in rows[:100]:
                files=list(db.files.find({'f':source['_id']},{'n':1,'x':1,'cap':1,'z':1,'c':1,'m':1},max_time_ms=30000).limit(501))
                if not files or len(files)!=source.get('n') or len(files)>500:
                    counts['held_incomplete_groups']+=1;continue
                actions=[]
                for doc in files:
                    a,why=proposed_prefix_move(source,doc,cfg)
                    if not a:counts['held_'+why]+=1
                    else:actions.append(a)
                if len(actions)!=len(files) or len({a['target'] for a in actions})!=1:continue
                a=actions[0]
                target=db.films.find_one({'_id':a['target']})
                if not same_identity(target,a['title'],a['year']) or target.get('locked') or not target.get('n'):
                    counts['held_target_identity']+=len(files);continue
                videos=db.files.find({'f':a['target'],'x':{'$in':sorted(VIDEO_EXTS|{x.upper() for x in VIDEO_EXTS})}},{'n':1}).limit(24)
                if not any((p:=parse_filename(v['n'])).kind=='movie' and p.year==a['year'] and normalize(p.title)==normalize(a['title']) for v in videos):
                    counts['held_target_video_evidence']+=len(files);continue
                counts['whole_groups_ready_for_new_preview']+=1;counts['files_ready_for_new_preview']+=len(files)
        result[label]={'counts':dict(counts),'truncated':len(rows)>100,'examples':examples}
    # Compare the frozen completed plan against current source membership,
    # without revealing token, Telegram identifiers, or raw captions.
    plan=db.settings.find_one({'_id':'film-v6-repair'})
    counts=Counter()
    if plan and plan.get('scope')=='prefix-audit' and plan.get('status')=='complete':
        counts.update({k:int(plan.get(k,0)) for k in ('proposed','applied','held','group_count')})
        prefix='film-v6-plan:'+plan['token']+':'
        groups=[r['group'] for r in db.settings.find({'_id':{'$regex':'^'+re.escape(prefix)}},{'group':1},max_time_ms=30000).limit(5001)]
        if len(groups)>5000:raise RuntimeError('Plan bound exceeded')
        counts['groups_read']=len(groups)
        for i in range(0,len(groups),75):
            batch=groups[i:i+75]
            actions=[a for g in batch for a in g.get('actions',[])]
            uids=[a['uid'] for a in actions]
            current={d['_id']:d for d in db.files.find({'_id':{'$in':uids}},{'f':1,'n':1,'x':1,'z':1,'c':1,'m':1,'cap':1},max_time_ms=30000)}
            targets={a['target'] for a in actions};sources={g['source']['_id'] for g in batch if g.get('source')}
            docs={d['_id']:d for d in db.films.find({'_id':{'$in':list(targets|sources)}},{'t':1,'y':1,'n':1,'locked':1},max_time_ms=30000)}
            for g in batch:
                if not g.get('source'):continue
                s=g['source'];sid=s['_id']
                for a in g['actions']:
                    d=current.get(a['uid']);t=docs.get(a['target']);live=docs.get(sid)
                    if d and d.get('f')==a['target']:counts['now_at_expected_target']+=1
                    elif not d:counts['now_missing_file_record']+=1
                    elif d.get('f')!=sid:counts['now_at_other_identity']+=1
                    elif source_digest([d])!=a['digest']:counts['now_at_source_changed_file_evidence']+=1
                    elif not live or live.get('locked') or normalize(live.get('t'))!=normalize(s.get('t')) or live.get('y')!=s.get('y'):counts['now_at_source_changed_identity']+=1
                    elif not t or t.get('locked') or normalize(t.get('t'))!=normalize(a['title']) or t.get('y')!=a['year'] or not t.get('n'):counts['now_at_source_changed_destination']+=1
                    else:counts['now_at_source_exact_file_and_identities_group_review']+=1
    result['completed_plan_current_state']=dict(counts)
    result['catalogue_writes']=0
    return result

if __name__=='__main__':
    try:
        with MongoClient(os.environ['FILM_MONGO_URI'],serverSelectionTimeoutMS=15000,timeoutMS=30000) as c:
            result=review(c[os.environ.get('FILM_DB') or 'moviebot'])
        print('PREFIX_FOLLOWUP',json.dumps(result,ensure_ascii=False),flush=True)
    except Exception as e:
        print('Prefix followup stopped:',type(e).__name__,flush=True)
        raise SystemExit(1)
