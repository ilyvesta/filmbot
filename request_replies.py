"""Shared, bounded request-reply menu and explicit custom reply prompt."""
from html import escape
from ui import Btn
TEMPLATES=(
 ("Already available","This title is already available in the bot. Please check the correct spelling and release year, then search again."),
 ("Unable to locate","Unfortunately, we haven't been able to locate this title yet. Your request remains open."),
 ("Not yet available","This title is not yet available in our catalogue. We'll keep your request open."),
 ("Working on it","We've received your request and are looking into it. Thank you for your patience."),
 ("More details needed","Please provide the correct title and release year, or season and episode number, so we can identify your request."),
 ("Version unavailable","The title is available, but the particular version you requested is not currently indexed."),
 ("Wrong bot","Please search for this title using the appropriate movie or series bot."),
 ("Added successfully","Your requested title has been added. Please search for it again."),
)
def menu(key,req):
    rows=[[Btn(label,f"ar:p{i}:{key}")] for i,(label,_) in enumerate(TEMPLATES)]
    rows.append([Btn("Custom reply",f"ar:custom:{key}"),Btn("Cancel",f"ar:cancel:{key}")])
    return f"<b>Reply to requesters</b>\n{escape(req['text'])}\nChoose a response. Nothing is sent until you confirm.",rows
def prompt(key):
    return f"<b>Request admin reply</b>\nKey: <code>{escape(key)}</code>\n\nReply to THIS message with your custom text. Ignore to cancel."
def prompt_key(message):
    text=str(getattr(message,"text",None) or getattr(message,"caption",None) or "")
    lines=text.splitlines()
    if len(lines)<2 or lines[0]!="Request admin reply" or not lines[1].startswith("Key: "):return None
    key=lines[1][5:].strip()
    return key if key and len(key.encode("utf-8"))<=54 else None
async def deliver(send,client,req,body):
    users=list(dict.fromkeys(req.get("users",[])))
    sent=0
    for u in users:
        if await send(client,u,f"💬 <b>Update on your request for {escape(req['text'])}:</b>\n\n{escape(body)}"):sent+=1
    return sent,len(users)
