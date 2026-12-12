"""Film schedule worker: preview by default, bounded cache-only apply."""
import asyncio, argparse, json, os, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bson import BSON
from store import MongoStore
from film_release_schedule import fetch_schedule,reconcile,status,score_recent,API
import aiohttp

async def main(apply=False):
    store=MongoStore(os.environ["FILM_MONGO_URI"],os.getenv("FILM_DB") or "moviebot")
    try:
        data=await reconcile(store,await fetch_schedule())
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            api=API(session,os.environ["TMDB_READ_TOKEN"])
            await asyncio.wait_for(score_recent(store,data,api),timeout=180)
            data["request_count"]+=api.calls
        rows=data["movies"]
        if not rows or not any(r["events"] for r in rows):raise RuntimeError("Empty film release schedule")
        size=len(BSON.encode({"_id":"schedule","data":data}))
        if size>1_000_000:raise RuntimeError("Film schedule exceeds cache budget")
        summary={"movies":len(rows),"events":sum(len(r["events"]) for r in rows),"matched":sum(bool(r["fid"]) for r in rows),"statuses":dict(Counter(status(r) for r in rows if r["events"])),"recent_scores":data["score_summary"],"requests":data["request_count"],"cache_bytes":size,"catalogue_writes":0,"telegram_posts":0,"cache_written":False}
        if apply:
            col=store.db.film_digest_control
            await col.update_one({"_id":"schedule"},{"$set":{"data":data}},upsert=True)
            actual=await col.find_one({"_id":"schedule"})
            if not actual or actual["data"]!=data:raise RuntimeError("Cache readback mismatch")
            summary["cache_written"]=True
        # Preview the same code the bot uses, with an in-memory cache overlay.
        from types import SimpleNamespace
        from unittest.mock import patch,AsyncMock
        from handlers import build_digest_draft,format_digest_post,digest_footer,digest_group_link
        from film_release_schedule import local_now
        settings=await store.settings()
        now=local_now();until=now.timestamp()
        since=float(settings.get("digest_last_cutoff") or until-86400)
        ctx=SimpleNamespace(store=store,settings=store.settings)
        if since<until:
            with patch("film_digest_control.snapshot",AsyncMock(return_value=data)):
                draft=await build_digest_draft(ctx,since,until)
            entries=[draft["entries"][fid] for fid in draft["order"]]
            assert all(float(entries[i].get("popularity",0))>=float(entries[i+1].get("popularity",0)) for i in range(len(entries)-1))
            summary["preview"]={"selected":len(entries),"scored":sum(bool(x.get("popularity")) for x in entries),"message_chars":len(format_digest_post(entries,"",digest_footer(settings),digest_group_link(settings))) if entries else 0}
        out=Path("film-schedule-preview");out.mkdir(exist_ok=True)
        (out/"summary.json").write_text(json.dumps(summary,indent=2))
        print("FILM_SCHEDULE_PREVIEW",json.dumps(summary),flush=True)
    finally:await store.db.client.close()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--apply",action="store_true")
    asyncio.run(main(p.parse_args().apply))
