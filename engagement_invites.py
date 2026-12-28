"""Single opt-in invitations, sent only upon actual private bot use."""
import logging
log=logging.getLogger(__name__)

async def maybe_invite(ctx,client,uid,day):
    try:
        if uid in ctx.banned:return
        from pyrogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as K
        s=await ctx.settings()
        if s.get("survey_active",True) and await ctx.store.claim_invite(uid,"survey",day):
            await client.send_message(uid,"Could you spare a minute for our community survey? It's optional.",
                reply_markup=K([[B("Take survey",callback_data="nav:survey"),B("Not now",callback_data="invite:skip")]]))
            return
        from chromatic_runtime import game_config,has_key
        if has_key() and (cfg:=await game_config(ctx))["enabled"] and cfg["public"] and await ctx.store.claim_invite(uid,"game",day):
            db=getattr(ctx.store,"db",None)
            if db is not None and await db.chromatic_players.find_one({"_id":uid},{"_id":1}):return
            await client.send_message(uid,"Try our daily film guessing game. Three films, three chances each day.",
                reply_markup=K([[B("Play",callback_data="chr:play"),B("Not now",callback_data="invite:skip")]]))
    except Exception:
        log.warning("Optional user invitation unavailable")
