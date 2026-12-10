"""Optional best-effort reactions and aggregated search-result measurements."""
import asyncio,time,re
from collections import OrderedDict
_recent=OrderedDict()
async def result(ctx,show,sent,group,found,started=None,artwork=None):
    if not sent:return
    stats=ctx.stats
    stats.add("result_group" if group else "result_private")
    if started is not None:
        stats.add("result_latency_ms",max(0,int((time.monotonic()-started)*1000)))
        stats.add("result_latency_count")
    if artwork is not None:
        stats.add("image_sent" if getattr(sent,"photo",None) else "image_fallback")
    if not group:return
    settings=await ctx.settings()
    if not settings.get("group_reactions",False):return
    msg=getattr(show,"source_message",None) or getattr(show,"movie_message",None)
    react=getattr(msg,"react",None)
    if not react:return
    key=(msg.chat.id,msg.id)
    now=time.monotonic()
    if key in _recent:return
    if len(_recent)>=2048:_recent.popitem(last=False)
    _recent[key]=now
    try:
        await asyncio.wait_for(react("👍" if found else "👀"),timeout=2)
        stats.add("reaction_sent")
    except Exception:stats.add("reaction_failed")
LANGUAGE=re.compile(r"(?i)\b(?:dub(?:bed)?|dual[ -]audio|multi[ -]audio|hindi|tamil|telugu|korean|english|french|spanish|arabic)\b")
def query_attributes(ctx,text):
    if LANGUAGE.search(text or ""):ctx.stats.add("search_language")
def report(t):
    def n(k):return int(t.get(k,0) or 0)
    rows=["","<b>Search experience · today</b>",
          f"Group / private searches: {n('search_group'):,} / {n('search_private'):,}",
          f"Title hits (group / private): {n('search_hit_group'):,} / {n('search_hit_private'):,}",
          f"Recognized misses (group / private): {n('miss_group'):,} / {n('miss_private'):,}",
          f"Suppressed group misses: {n('group_ignored_miss'):,}",
          f"Quality queries / unavailable: {n('search_quality'):,} / {n('quality_unavailable'):,}",
          f"Language-related queries: {n('search_language'):,}",
          f"Unavailable series versions: {n('version_unavailable'):,}",
          f"File taps (group / private): {n('file_tap_group'):,} / {n('file_tap_private'):,}",
          f"Direct group deliveries / handovers: {n('group_delivery_direct'):,} / {n('group_delivery_handover'):,}",
          f"Requests closed as fulfilled: {n('request_fulfilled'):,}",
          f"Request replies delivered / attempted: {n('request_reply_sent'):,} / {n('request_reply_attempted'):,}",
          f"Corrected searches: {n('search_corrected'):,}",
          f"Results sent: {n('result_group')+n('result_private'):,}",
          f"Images sent / fallback: {n('image_sent'):,} / {n('image_fallback'):,}",
          f"Reactions accepted / failed: {n('reaction_sent'):,} / {n('reaction_failed'):,}",
          f"Potential duplicate copies hidden (display events): {n('duplicate_hidden'):,}"]
    if n("result_latency_count"):rows.append(f"Mean result latency: {n('result_latency_ms')/n('result_latency_count')/1000:.2f}s")
    return rows
