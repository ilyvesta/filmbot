"""Optional best-effort reactions and aggregated search-result measurements."""
import asyncio,time,re
from collections import OrderedDict
_recent=OrderedDict()
async def result(ctx,show,sent,group,found,started=None,artwork=None):
    if not sent:return
    stats=ctx.stats
    stats.add("result_group" if group else "result_private")
    if found:stats.add("available_result_group" if group else "available_result_private")
    if started is not None:
        ms=max(0,int((time.monotonic()-started)*1000))
        stats.add("result_latency_ms",ms)
        stats.add("latency_lt_1s" if ms<1000 else "latency_lt_3s" if ms<3000 else "latency_lt_5s" if ms<5000 else "latency_ge_5s")
        stats.add("result_latency_count")
    if artwork is not None:
        stats.add("image_sent" if getattr(sent,"photo",None) else "image_fallback")
    settings=await ctx.settings()
    # Private reactions acknowledge successful results only; group misses may
    # receive the existing eyes reaction. Ignore suppressed conversational text.
    if not group and not found:return
    if not settings.get("group_reactions" if group else "private_reactions",False):return
    msg=getattr(show,"source_message",None) or getattr(show,"movie_message",None)
    react=getattr(msg,"react",None)
    if not react:return
    key=(msg.chat.id,msg.id)
    now=time.monotonic()
    if key in _recent:return
    if len(_recent)>=2048:_recent.popitem(last=False)
    _recent[key]=now
    try:
        accepted=await asyncio.wait_for(react("👍" if found else "👀"),timeout=2)
        stats.add("reaction_failed" if accepted is False else "reaction_sent")
    except Exception:stats.add("reaction_failed")
LANGUAGE=re.compile(r"(?i)\b(?:dub(?:bed)?|dual[ -]audio|multi[ -]audio|hindi|tamil|telugu|korean|english|french|spanish|arabic)\b")
def query_attributes(ctx,text):
    terms={x.group().casefold().replace(" ","_").replace("-","_") for x in LANGUAGE.finditer(text or "")}
    if terms:ctx.stats.add("search_language")
    for term in terms:ctx.stats.add("language_"+term)
def mark_conversion(ctx,state,group):
    # Count the first successful direct delivery per tracked search screen, not every file.
    if not state:return
    if isinstance(state,dict):
        if not state.get("research_result") or state.get("research_converted"):return
        state["research_converted"]=True
    else:
        if not getattr(state,"research_result",False) or getattr(state,"research_converted",False):return
        state.research_converted=True
    ctx.stats.add("converted_group" if group else "converted_private")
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
          f"Search screens with direct delivery (group / private): {n('converted_group'):,} / {n('converted_private'):,}",
          f"Available result screens (group / private): {n('available_result_group'):,} / {n('available_result_private'):,}",
          f"Results sent: {n('result_group')+n('result_private'):,}",
          f"Images sent / fallback: {n('image_sent'):,} / {n('image_fallback'):,}",
          f"Reactions accepted / failed: {n('reaction_sent'):,} / {n('reaction_failed'):,}",
          f"Potential duplicate copies hidden (display events): {n('duplicate_hidden'):,}"]
    if n("result_latency_count"):
        rows.append(f"Mean result latency: {n('result_latency_ms')/n('result_latency_count')/1000:.2f}s")
        rows.append(f"Response times (&lt;1s / 1–3s / 3–5s / ≥5s): {n('latency_lt_1s')} / {n('latency_lt_3s')} / {n('latency_lt_5s')} / {n('latency_ge_5s')}")
    qualities=[q for q in ("360p","480p","540p","576p","720p","1080p","1440p","2160p") if n("quality_"+q)]
    if qualities:rows.append("Quality demand: "+" · ".join(f"{q}: {n('quality_'+q)}" for q in qualities))
    languages=[q for q in ("hindi","tamil","telugu","korean","english","french","spanish","arabic","dub","dubbed","dual_audio","multi_audio") if n("language_"+q)]
    if languages:rows.append("Language indicators: "+" · ".join(f"{q}: {n('language_'+q)}" for q in languages))
    return rows
