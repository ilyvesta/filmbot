"""Feature-gated Telegram integration; no changes to existing film delivery or Exivum."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from html import escape
import io
import logging
import os
import secrets
import time
from zoneinfo import ZoneInfo

from chromatic_api import Cinechroma, ProviderError, normalize_barcode, SOURCE_URL
from chromatic_game import choose_challenge, ordered_options, render_png, score, streak, week_start, round_key, next_round, win_streak, ROUNDS

log=logging.getLogger(__name__)
LAGOS=ZoneInfo("Africa/Lagos")
CACHE_SECONDS=7*86400
NOTICE_BATCH=25

def has_key():
    return bool(os.environ.get("CINECHROMA_API_KEY"))

def enabled():
    return os.environ.get("CHROMATIC_ENABLED","").lower() == "yes" and bool(os.environ.get("CINECHROMA_API_KEY"))

def public_enabled():
    return os.environ.get("CHROMATIC_PUBLIC","").lower()=="yes"

def allowed(ctx,uid,public=None):
    return uid not in ctx.banned and ((public_enabled() if public is None else public) or uid in ctx.cfg.admins)

def current_day():
    return datetime.now(LAGOS).date().isoformat()

def notice_hour():
    try: return min(23,max(0,int(os.environ.get("CHROMATIC_NOTICE_HOUR","19"))))
    except ValueError: return 19

async def game_config(ctx):
    s=await ctx.settings()
    return {"enabled":has_key() and s.get("filtr_enabled",enabled()),
            "public":s.get("filtr_public",public_enabled()),
            "hour":s.get("filtr_hour",notice_hour())}

class Game:
    def __init__(self,ctx):
        self.ctx=ctx
        db=ctx.store.db
        self.cache=db.chromatic_cache
        self.days=db.chromatic_days
        self.players=db.chromatic_players
        self.attempts=db.chromatic_attempts
        self.lock=asyncio.Lock()
        self.retry_after=0

    @staticmethod
    def _fetch(saved=None):
        api=Cinechroma(os.environ.get("CINECHROMA_API_KEY"))
        prior=(saved or {}).get("updated",0)
        since=datetime.fromtimestamp(prior,timezone.utc).isoformat() if prior else None
        rows=api.list_films(updated_since=since)
        result={f["imdb"]:f for f in (saved or {}).get("films",[])}
        for i in range(0,len(rows),100):
            for raw in api.batch([r["imdbId"] for r in rows[i:i+100]]):
                film=normalize_barcode(raw)
                if film:result[film["imdb"]]=film
                else:result.pop(raw["imdbId"],None)
        if len(result)<50:raise ProviderError("Not enough usable film barcodes")
        return list(result.values())

    async def catalogue(self):
        async with self.lock:
            saved=await self.cache.find_one({"_id":"catalogue"})
            if saved and time.time()-saved.get("updated",0)<CACHE_SECONDS:
                return saved["films"]
            if self.retry_after>time.time():
                if saved and saved.get("films"):return saved["films"]
                raise ProviderError("Provider retry is cooling down")
            try:
                started=time.time()
                films=await asyncio.to_thread(self._fetch,saved)
                await self.cache.replace_one({"_id":"catalogue"},{"_id":"catalogue","updated":started,"films":films},upsert=True)
                return films
            except Exception:
                self.retry_after=time.time()+3600
                if saved and saved.get("films"):
                    log.warning("Chromatic refresh unavailable; using private cached data")
                    return saved["films"]
                raise

    async def challenge(self,day,number=1):
        key=round_key(day,number)
        from pymongo.errors import DuplicateKeyError
        existing=await self.days.find_one({"_id":key})
        if existing:return existing
        films=await self.catalogue()
        async with self.lock:
            existing=await self.days.find_one({"_id":key})
            if existing:return existing
            past=[d["answer"] async for d in self.days.find({"_id":{"$lt":key}},{"answer":1}).sort("_id",-1)]
            item=choose_challenge(key,films,past)
            try:await self.days.insert_one(item)
            except DuplicateKeyError:return await self.days.find_one({"_id":key})
            return item

    async def player(self,uid):
        from pymongo import ReturnDocument
        return await self.players.find_one_and_update({"_id":uid},{"$setOnInsert":{"alias":"Player "+secrets.token_hex(3).upper(),"subscribed":False}},upsert=True,return_document=ReturnDocument.AFTER)

    async def set_subscription(self,uid,value):
        await self.player(uid)
        await self.players.update_one({"_id":uid},{"$set":{"subscribed":value}})

    async def attempt(self,uid,challenge,index):
        from pymongo.errors import DuplicateKeyError
        key=challenge["_id"]
        day=key[:10]
        number=int(key.split(":")[1]) if ":" in key else 1
        picked,points=score(challenge,uid,index) if index is not None else (None,0)
        p=await self.player(uid)
        entry={"_id":f"{uid}:{key}","uid":uid,"day":day,"round":number,"picked":picked,"points":points,"alias":p["alias"],"passed":index is None}
        try:await self.attempts.insert_one(entry)
        except DuplicateKeyError:return await self.attempts.find_one({"_id":entry["_id"]}),False
        return entry,True

    async def today(self,uid,day):
        return [a async for a in self.attempts.find({"uid":uid,"day":day})]

    async def stats(self,uid,day):
        attempts=[d async for d in self.attempts.find({"uid":uid},{"day":1,"round":1,"points":1}).sort("day",-1)]
        return streak([d["day"] for d in attempts],day),win_streak(attempts,day)

    async def top(self,day):
        cursor=await self.attempts.aggregate([
            {"$match":{"day":{"$gte":week_start(day),"$lte":day},"points":{"$gt":0}}},
            {"$group":{"_id":"$uid","score":{"$sum":"$points"},"alias":{"$first":"$alias"}}},
            {"$sort":{"score":-1,"alias":1}},{"$limit":10}])
        return [d async for d in cursor]

    def rows(self,item,uid,subscribed=False):
        from pyrogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as K
        options=ordered_options(item,uid)
        key=item["_id"]
        day=key[:10]
        number=int(key.split(":")[1]) if ":" in key else 1
        buttons=[[B(f'{f["title"][:48]} ({f["year"]})',callback_data=f'chr:a:{day}:{number}:{i}')] for i,f in enumerate(options)]
        buttons.append([B("Pass",callback_data=f"chr:p:{day}:{number}")])
        return K(buttons)

    async def show(self,client,uid,day=None):
        from pyrogram.enums import ParseMode
        from pyrogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as K
        day=day or current_day()
        attempts=await self.today(uid,day)
        number=next_round(attempts)
        p=await self.player(uid)
        if number is None:
            played,wins=await self.stats(uid,day)
            correct=sum(a["points"]>0 for a in attempts)
            return await client.send_message(uid,f"<b>You're done for today!</b>\n{correct}/3 correct · {correct*100} points\nPlay streak: {played} days\nWin streak: {wins} rounds\n\nCome back tomorrow.",parse_mode=ParseMode.HTML,
                reply_markup=K([[B("Stats",callback_data="chr:stats"),B("Rank",callback_data="chr:top")],[B("Stop reminders" if p.get("subscribed") else "Daily reminder",callback_data="chr:off" if p.get("subscribed") else "chr:on")],[B("Credits",callback_data="nav:credits")]]))
        item=await self.challenge(day,number)
        f=io.BytesIO(render_png(item["colors"]))
        f.name="filtr.png"
        return await client.send_photo(uid,f,caption=f'<b>filtr · {number}/{ROUNDS}</b>\nWhich film is this?\n\n<a href="{SOURCE_URL}">Cinechroma</a>',
                                       reply_markup=self.rows(item,uid),parse_mode=ParseMode.HTML)

    async def reveal(self,uid,item,entry):
        answer=next(f for f in item["options"] if f["imdb"]==item["answer"])
        title=escape(answer["title"])
        line="Correct! +100 points" if entry["points"] else ("Passed" if entry.get("passed") else "Not quite")
        return f'<b>{line}</b>\n{title} ({answer["year"]})\n\n<a href="{SOURCE_URL}">Cinechroma</a>'

    async def stats_text(self,uid):
        day=current_day()
        attempts=await self.today(uid,day)
        played,wins=await self.stats(uid,day)
        correct=sum(a["points"]>0 for a in attempts)
        return f"<b>Your stats</b>\nToday: {len(attempts)}/{ROUNDS} played · {correct} correct\nPlay streak: {played} days\nWin streak: {wins} rounds"

    async def leaderboard(self,uid):
        day=current_day()
        rows=await self.top(day)
        result=["<b>filtr · Weekly leaderboard</b>"]
        if not rows:result.append("No correct answers yet this week.")
        for i,r in enumerate(rows,1):
            label="You" if r["_id"]==uid else escape(r["alias"])
            result.append(f"{i}. {label} — {r['score']}")
        result.append("\nPlay with /play")
        return "\n".join(result)

    async def run(self,client):
        try:
            await self.attempts.create_index([("day",1),("points",1)])
            await self.attempts.create_index([("uid",1),("day",-1)])
            await self.players.create_index([("subscribed",1),("last_notice_day",1)])
        except Exception:
            log.warning("Chromatic could not prepare indexes; no background sends")
            return
        while True:
            try:
                now=datetime.now(LAGOS)
                cfg=await game_config(self.ctx)
                if self.ctx.ready and cfg["enabled"] and now.hour>=cfg["hour"]:
                    day=now.date().isoformat()
                    criteria={"subscribed":True,"last_notice_day":{"$ne":day}}
                    batch=[r async for r in self.players.find(criteria,{"_id":1}).limit(NOTICE_BATCH)]
                    if batch:
                        await self.challenge(day) # provider failure must not claim notifications
                    for r in batch:
                        uid=r["_id"]
                        if uid in self.ctx.banned:
                            await self.players.update_one({"_id":uid},{"$set":{"subscribed":False}})
                            continue
                        if not allowed(self.ctx,uid,cfg["public"]):
                            # Retain opt-in state but advance this day's claim while the private pilot is active.
                            await self.players.update_one({"_id":uid,**criteria},{"$set":{"last_notice_day":day}})
                            continue
                        # At most one send per player/day even after restart. A failed send is not retried.
                        claim=await self.players.update_one({"_id":uid,**criteria},{"$set":{"last_notice_day":day}})
                        if not claim.modified_count:continue
                        try:
                            if next_round(await self.today(uid,day)) is not None:
                                await self.show(client,uid,day)
                        except Exception:
                            log.warning("Chromatic daily send failed")
                        await asyncio.sleep(0.25)
            except asyncio.CancelledError:raise
            except Exception:
                log.warning("Chromatic background tick failed")
            await asyncio.sleep(60)


def register(client,ctx):
    """Register before generic callbacks; existing environment settings are migration defaults."""
    if not has_key():return None
    from pyrogram import filters
    from pyrogram.enums import ParseMode
    from pyrogram.handlers import MessageHandler,CallbackQueryHandler
    game=Game(ctx)

    async def command(client,message):
        if not message.from_user:return
        uid=message.from_user.id
        cmd=message.command[0].lower()
        try:
            cfg=await game_config(ctx)
            if cmd=="playadmin":
                if uid not in ctx.cfg.admins:return
                args=message.command[1:]
                if args and args[0] in ("on","off","private","public"):
                    key="filtr_enabled" if args[0] in ("on","off") else "filtr_public"
                    await ctx.set_setting(key,args[0] in ("on","public"))
                    try:
                        from bot_menu import refresh_commands
                        await refresh_commands(client,ctx)
                    except Exception:
                        log.warning("Could not refresh command menu")
                elif len(args)==2 and args[0]=="time" and args[1].isdigit() and 0<=int(args[1])<=23:
                    await ctx.set_setting("filtr_hour",int(args[1]))
                cfg=await game_config(ctx)
                return await message.reply_text(f"filtr: {'on' if cfg['enabled'] else 'off'} · {'public' if cfg['public'] else 'private'} · {cfg['hour']:02d}:00 Lagos.\n/playadmin on | off | private | public | time 19")
            if not cfg["enabled"] or not allowed(ctx,uid,cfg["public"]):return
            await ctx.track_user(uid)
            if cmd in ("play_on","chromatic_on"):
                await game.set_subscription(uid,True)
                await message.reply_text(f"Daily reminder set for {cfg['hour']:02d}:00 Lagos time. /play_off to stop.")
            elif cmd in ("play_off","chromatic_off"):
                await game.set_subscription(uid,False)
                await message.reply_text("Daily reminders stopped. You can still /play anytime.")
            elif cmd=="play_stats":
                await message.reply_text(await game.stats_text(uid),parse_mode=ParseMode.HTML)
            elif cmd in ("rank","play_top","chromatic_top"):
                await message.reply_text(await game.leaderboard(uid),parse_mode=ParseMode.HTML)
            else:await game.show(client,uid)
        except Exception:
            log.warning("filtr command failed")
            await message.reply_text("The game is temporarily unavailable. Try again later.")

    async def callback(client,query):
        uid=query.from_user.id
        cfg=await game_config(ctx)
        if not cfg["enabled"] or not allowed(ctx,uid,cfg["public"]) or not query.message or query.message.chat.id!=uid:
            await query.answer("The game is not available here.",show_alert=True);return
        data=query.data
        try:
            await ctx.track_user(uid)
            if data=="chr:play":
                await query.answer()
                await game.show(client,uid)
            elif data=="chr:stats":
                await query.answer()
                await client.send_message(uid,await game.stats_text(uid),parse_mode=ParseMode.HTML)
            elif data=="chr:top":
                await query.answer()
                await client.send_message(uid,await game.leaderboard(uid),parse_mode=ParseMode.HTML)
            elif data in ("chr:on","chr:off"):
                on=data=="chr:on"
                await game.set_subscription(uid,on)
                await query.answer(f"Daily reminder {'enabled' if on else 'disabled'}.",show_alert=True)
            elif data.startswith(("chr:a:","chr:p:")):
                parts=data.split(":")
                day=parts[2]
                passing=parts[1]=="p"
                number=int(parts[3]) if passing or len(parts)==5 else 1
                index=None if passing else int(parts[-1])
                if day!=current_day() or number not in range(1,ROUNDS+1) or (index is not None and index not in range(4)):
                    await query.answer("This round has expired. Use /play.",show_alert=True);return
                if number!=next_round(await game.today(uid,day)):
                    await query.answer("This round is already closed. Use /play to continue.",show_alert=True);return
                item=await game.challenge(day,number)
                entry,fresh=await game.attempt(uid,item,index)
                await query.answer()
                if fresh:
                    try:await query.message.edit_caption(await game.reveal(uid,item,entry),reply_markup=None,parse_mode=ParseMode.HTML)
                    finally:await game.show(client,uid,day)
            else:await query.answer("Unknown action.",show_alert=True)
        except Exception:
            log.warning("filtr callback failed")
            try:await query.answer("Game temporarily unavailable. Use /play.",show_alert=True)
            except Exception:pass

    client.add_handler(MessageHandler(command,filters.private & filters.command(["play","play_stats","rank","play_on","play_off","play_top","playadmin","chromatic","chromatic_on","chromatic_off","chromatic_top"])))
    client.add_handler(CallbackQueryHandler(callback,filters.regex(r"^chr:")))
    return game
