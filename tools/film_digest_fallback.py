"""FilmBot external fallback; read-only preview unless --apply is explicit."""
import argparse,asyncio,json,os,sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import aiohttp
from store import MongoStore
from film_release_schedule import local_now
from film_digest_control import col,deadline_draft,deadline_tick

class TelegramAPI:
    def __init__(self,session,token):
        self.session=session
        self.token=token
        self.me=None
    async def request(self,method,payload):
        # Never log URLs, response bodies, or original network exceptions:
        # Telegram credentials are part of the URL.
        try:
            async with self.session.post("https://api.telegram.org/bot"+self.token+"/"+method,json=payload) as res:
                data=await res.json(content_type=None)
                status=res.status
        except Exception:
            raise RuntimeError("Telegram request outcome uncertain") from None
        if status!=200 or not data.get("ok"):
            raise RuntimeError("Telegram API rejected request (HTTP "+str(status)+")")
        return data["result"]
    async def verify(self,marker):
        me=await self.request("getMe",{})
        if not me.get("is_bot") or me.get("id")!=marker.get("bot_id"):
            raise RuntimeError("Fallback token does not belong to the deployed FilmBot")
        self.me=SimpleNamespace(username=me["username"])
    async def send_message(self,chat,text,parse_mode=None,disable_web_page_preview=True,**kwargs):
        d=await self.request("sendMessage",{"chat_id":chat,"text":text,"parse_mode":"HTML","link_preview_options":{"is_disabled":True}})
        if not d.get("message_id"):raise RuntimeError("No confirmed Telegram receipt")
        return SimpleNamespace(id=d["message_id"])


class ExternalContext:
    def __init__(self,store):
        self.store=store
        self._settings=None
        self.bot_username=""
    async def settings(self):return await self.store.settings()
    async def set_setting(self,key,value):await self.store.set_setting(key,value)

async def main(apply=False):
    if apply:raise RuntimeError("External publication is disabled; only the live bot may publish.")
    store=MongoStore(os.environ["FILM_MONGO_URI"],os.getenv("FILM_DB") or "moviebot")
    try:
        ctx=ExternalContext(store)
        marker=await col(ctx).find_one({"_id":"runtime"}) or {}
        now=local_now()
        if not apply:
            from handlers import format_digest_post,digest_footer,digest_group_link
            preview_now=max(now,now.replace(hour=13,minute=0,second=0,microsecond=0))
            draft=await deadline_draft(ctx,preview_now)
            settings=await ctx.settings()
            text=format_digest_post([draft["entries"][fid] for fid in draft["order"]],marker.get("username",""),digest_footer(settings),digest_group_link(settings)) if draft else ""
            print("FILM_FALLBACK_PREVIEW",json.dumps({"selected":len(draft["order"]) if draft else 0,"message_chars":len(text),"runtime_registered":marker.get("protocol")==1,"telegram_posts":0,"database_writes":0}),flush=True)
            return
        if marker.get("protocol")!=1 or not marker.get("bot_id"):raise RuntimeError("Deploy verified FilmBot runtime first")
        token=os.environ.get("FILM_DIGEST_BOT_TOKEN")
        if not token:raise RuntimeError("FILM_DIGEST_BOT_TOKEN missing")
        if await deadline_draft(ctx,now) is None:
            print("FILM_FALLBACK",json.dumps({"status":"nothing_due"}),flush=True);return
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as session:
            client=TelegramAPI(session,token)
            await client.verify(marker)
            ctx.bot_username=client.me.username
            result=await deadline_tick(ctx,client,now)
            print("FILM_FALLBACK",json.dumps(result),flush=True)
            if result["status"]=="not_sent":raise RuntimeError("Publication not confirmed; inspect shared claim")
    finally:await store.db.client.close()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--apply",action="store_true")
    asyncio.run(main(p.parse_args().apply))
