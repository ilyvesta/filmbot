"""Validate recovered expansion artifact against the exact existing branch bundle."""
import json,sys,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from movie_cards import valid_card,MAX_CARDS
from collections import Counter
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
old=read("movie-metadata.json");old_art=read("backdrops.json")
new=read("recovered/movie-metadata.json");art=read("recovered/backdrops.json");summary=read("recovered/film-metadata-expansion.json")
assert len(old)==2000 and len(new)==MAX_CARDS==5000
assert all(new.get(k)==v for k,v in old.items())
assert len({v["tmdb"] for v in new.values()})==len(new)
assert all(re.fullmatch(r"[a-f0-9]{10}",k) and valid_card(v) for k,v in new.items())
assert len(art)==4905 and len(old_art)==1985 and all(art.get(k)==v for k,v in old_art.items())
assert all(k in new and v["tmdb"]==new[k]["tmdb"] and re.fullmatch(r"/[A-Za-z0-9_-]+\.(?:jpg|png|webp)",v["backdrop"],re.I) for k,v in art.items())
assert summary["total"]==5000 and summary["original_retained"]==2000 and summary["added"]==3000 and summary["backdrops"]==len(art) and summary["database_writes"]==0
assert dict(Counter(v.get("selection_source") for k,v in new.items() if k not in old))==summary["sources"]
for p in ("movie-metadata.json","backdrops.json","film-metadata-expansion.json"):
    Path(p).write_bytes((Path("recovered")/p).read_bytes())
print("RECOVERY_VALIDATED",json.dumps(summary),flush=True)
