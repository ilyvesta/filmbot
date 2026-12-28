"""Private data-access and quality check; no dataset upload, DB access or Telegram sends."""
import collections
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chromatic_api import Cinechroma, normalize_barcode, ProviderError

def main():
    api = Cinechroma(os.environ.get("CINECHROMA_API_KEY"))
    rows = api.list_films()
    print(f"Cinechroma API authenticated; listed {len(rows)} distinct film IDs",flush=True)
    valid, found = {}, set()
    for start in range(0,len(rows),100):
        ids = [x["imdbId"] for x in rows[start:start+100]]
        for raw in api.batch(ids):
            found.add(raw["imdbId"])
            film = normalize_barcode(raw)
            if film:
                valid[film["imdb"]] = film
        print(f"Checked {min(start+100,len(rows))}/{len(rows)} films; {len(valid)} usable",flush=True)
    print(f"RESULT listed={len(rows)} returned={len(found)} usable={len(valid)} requests={api.requests}",flush=True)
    by_decade = collections.Counter(r["year"]//10*10 for r in valid.values())
    print("Decades:", ", ".join(f"{k}s={v}" for k,v in sorted(by_decade.items())),flush=True)
    if len(valid)<50:
        raise ProviderError("Insufficient validated challenge coverage")

if __name__ == "__main__":
    try:
        main()
    except ProviderError as exc:
        raise SystemExit(str(exc)) from None
