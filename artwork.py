"""Read-only artwork sidecar keyed by verified catalogue ID and TMDB ID."""
from pathlib import Path
from functools import lru_cache
import json,re
PATH=Path(__file__).with_name("backdrops.json")
VALID=re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|png|webp)",re.I)
@lru_cache(maxsize=1)
def registry():
    try:
        if not PATH.exists() or PATH.stat().st_size>2_000_000:return {}
        rows=json.loads(PATH.read_text())
        if not isinstance(rows,dict) or len(rows)>5000:return {}
        return {k:v for k,v in rows.items() if isinstance(v,dict) and type(v.get("tmdb")) is int and isinstance(v.get("backdrop"),str) and VALID.fullmatch(v["backdrop"])}
    except (OSError,ValueError,TypeError):return {}
def image_url(key,meta,style="banner",poster_size="w500"):
    if not meta or style=="text":return None
    row=registry().get(key)
    if style=="banner" and row and row["tmdb"]==meta.get("tmdb"):
        return "https://image.tmdb.org/t/p/w780"+row["backdrop"]
    p=meta.get("poster")
    return "https://image.tmdb.org/t/p/"+poster_size+p if isinstance(p,str) and VALID.fullmatch(p) else None
def image_style(settings,group=False):
    v=settings.get("group_image_style" if group else "private_image_style","banner")
    return v if v in ("banner","poster","text") else "banner"
def next_style(style):
    styles=("banner","poster","text")
    return styles[(styles.index(style)+1)%len(styles)]
