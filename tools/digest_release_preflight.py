"""Read-only release activation audit. Never sends a Telegram message."""
import asyncio,json,os,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import aiohttp

async def main():
    from tools.film_digest_fallback import TelegramAPI
    from store import MongoStore
    store=MongoStore(os.environ["FILM_MONGO_URI"],os.getenv("FILM_DB") or "moviebot")
    col=store.db["film_digest_control"]
    try:
        row=await col.find_one({"_id":"schedule"}) or {}
        data=row.get("data") or {}
        assert data.get("schema")==1 and data.get("fetched_at"),"Missing validated schedule cache"
        settings=await store.settings()
        marker=await col.find_one({"_id":"runtime"}) or {}
        token=os.getenv("FILM_DIGEST_BOT_TOKEN")
        token_status="missing"
        if token:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                client=TelegramAPI(session,token)
                me=await client.request("getMe",{})
                if not me.get("is_bot"):raise RuntimeError("Invalid bot identity")
                token_status="awaiting_runtime_marker"
                if marker.get("protocol")==1:
                    if me.get("id")!=marker.get("bot_id"):raise RuntimeError("Configured token does not match deployed bot")
                    token_status="verified"
        print("DIGEST_RELEASE_PREFLIGHT",json.dumps({
            "cache_verified":True,"cache_age_seconds":round(time.time()-float(data["fetched_at"])),
            "publishing_enabled":bool(settings.get("digest_enabled")),
            "channel_configured":bool(settings.get("digest_channel")),
            "deadline_enabled":bool(settings.get("film_digest_deadline",True)),
            "runtime_registered":marker.get("protocol")==1 and bool(marker.get("bot_id")),
            "fallback_token":token_status,
            "schedule_enabled":os.getenv("SCHEDULE_ENABLED")=="true",
            "fallback_enabled":os.getenv("FALLBACK_ENABLED")=="true",
            "database_writes":0,"telegram_posts":0
        }),flush=True)
    finally:
        await store.db.client.close()

if __name__=="__main__":asyncio.run(main())
