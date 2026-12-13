"""Capture a reusable ID only for the same accessible, unprotected media.
No reconstruction from unique IDs and no automatic deletion on lookup failure."""
def media_id(message,uid):
    if not isinstance(uid,str) or not uid:return None
    if not message or getattr(message,"empty",False) or getattr(message,"has_protected_content",False) or getattr(getattr(message,"chat",None),"has_protected_content",False):
        return None
    media=getattr(message,"document",None) or getattr(message,"video",None) or getattr(message,"audio",None)
    if not media or getattr(media,"file_unique_id",None)!=uid:return None
    value=getattr(media,"file_id",None)
    return value if isinstance(value,str) and 0<len(value)<=4096 else None

async def remember(store,rec,message):
    value=media_id(message,rec.uid)
    if not value or value==getattr(rec,"tg_file_id",None):return
    try:
        await store.remember_media_id(rec.uid,value)
        rec.tg_file_id=value
    except Exception:
        # A cache write failure must not fail ordinary delivery.
        import logging
        logging.getLogger(__name__).warning("Media reference persistence unavailable for indexed record")


def selectable(rec):
    """Unknown availability is not failure; a stored ID may still permit a send."""
    return getattr(rec,"source_state",None) not in ("missing","mismatch") or bool(getattr(rec,"tg_file_id",None))


def configure_channel_range(channels):
    """Pyrogram 2's old channel range excludes newer, larger Telegram IDs.
    Extend only to the explicitly configured channel IDs within Telegram's
    channel-shaped numeric range; Telegram still authorizes every access."""
    from pyrogram import utils
    legacy_min=getattr(utils,"MIN_CHANNEL_ID",None)
    if legacy_min is None:return  # Kurigram already uses the modern peer range.
    newer=[int(ch) for ch in channels if -1009999999999 <= int(ch) < legacy_min]
    if newer:utils.MIN_CHANNEL_ID=min(legacy_min,*newer)
