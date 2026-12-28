"""Reversible, opt-in release display suppression. Never writes or removes records."""
import re
from collections import defaultdict
from release_filename import preferred_filename
ENC=re.compile(r"(?i)(?:[-._ ])(psa|pahe(?:\.in)?)(?:\.(?:mkv|mp4))?$")
def norm(x):return str(x or "").casefold().strip()
def get(r,a,b):return getattr(r,a,getattr(r,b,None))
def sig(r):
    from multipart_release import split_part
    if split_part(getattr(r,"name","")):return None
    if getattr(r,"adopted",False) or getattr(r,"special",False):return None
    size=int(getattr(r,"size",0) or 0)
    if size<=0:return None
    name=preferred_filename(getattr(r,"name",""),getattr(r,"caption",""))
    if not ENC.search(name):return None
    # Require the full release filename, including the encoder and format.
    ext=norm(getattr(r,"ext",None))
    res=norm(get(r,"resolution","res")); codec=norm(getattr(r,"codec",None));source=norm(get(r,"source","src"))
    if ext not in ("mkv","mp4") or not all((res,codec,source)):return None
    identity=get(r,"sid","film")
    if not identity:return None
    attrs=(identity,getattr(r,"year",None),getattr(r,"kind",None),getattr(r,"season",None),tuple(getattr(r,"episodes",()) or ()),getattr(r,"absolute",None),getattr(r,"part",None),res,codec,source,ext,tuple(sorted(norm(x) for x in (get(r,"languages","langs") or ()))),tuple(sorted(norm(x) for x in (getattr(r,"tags",()) or ()))),norm(name))
    return attrs
def visible(records,tolerance=500_000):
    groups=defaultdict(list)
    for i,r in enumerate(records):
        key=sig(r)
        if key is not None:groups[key].append((i,r))
    hidden=set()
    for group in groups.values():
        group.sort(key=lambda x:(x[1].size,x[0]))
        cluster=[];anchor=None
        def flush():
            if len(cluster)<2:return
            # Prefer complete filename/clean caption evidence, then stable existing order.
            best=max(cluster,key=lambda x:(len(preferred_filename(x[1].name,getattr(x[1],"caption",""))),len(str(getattr(x[1],"caption","") or "").split("\n")[0]),-x[0]))
            hidden.update(i for i,_ in cluster if i!=best[0])
        for item in group:
            if anchor is None or item[1].size-anchor<=tolerance:
                if anchor is None:anchor=item[1].size
                cluster.append(item)
            else:
                flush();cluster=[item];anchor=item[1].size
        flush()
    return [r for i,r in enumerate(records) if i not in hidden],len(hidden)
