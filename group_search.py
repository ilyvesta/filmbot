"""Conservative group miss classification and structured movie quality queries."""
import re
YEAR=re.compile(r"(?<!\d)(?:19\d{2}|20\d{2})(?!\d)")
SERIES=re.compile(r"(?i)\b(?:s\d{1,3}(?:\s*e\d{1,4})?|season\s*\d{1,3}|episode\s*\d{1,4}|\d{1,3}x\d{1,4})\b")
QUALITY=re.compile(r"(?i)(?<![\w])(?:360p|480p|540p|576p|720p|1080p|1440p|2160p|4k|uhd)(?![\w])")
CHATTER=re.compile(r"(?i)\b(?:thank(?:s| you)|good morning|good evening|please help|how are you|anyone here|can someone|who has|what is|join|subscribe)\b")
def quality_query(text):
    text=str(text or "").strip()
    matches=list(QUALITY.finditer(text))
    if len(matches)!=1:return text,None
    m=matches[0]
    # Require a standalone suffix or a quality immediately before a trailing year.
    tail=text[m.end():].strip(" ._()-")
    if tail and not YEAR.fullmatch(tail):return text,None
    title=(text[:m.start()].rstrip(" ._(-")+" "+tail).strip()
    if not re.search(r"[A-Za-z]",title):return text,None
    return title,normalize_quality(m.group())
def normalize_quality(value):
    q=str(value or "").casefold().strip()
    return "2160p" if q in ("4k","uhd","2160p") else q
def miss_mode(settings):
    mode=settings.get("group_miss_mode")
    return mode if mode in ("silent","smart","all") else ("smart" if settings.get("group_silent_miss",True) else "all")
def identified(text,kind):
    text=str(text or "").strip()
    if not text or len(text)>160 or not re.search(r"[A-Za-z]",text) or re.search(r"https?://|t\.me/|@\w+",text,re.I) or CHATTER.search(text):return False
    if kind=="series":
        return bool(SERIES.search(text) and re.search(r"[A-Za-z]{2,}",SERIES.sub("",text)))
    if SERIES.search(text):return False
    title,q=quality_query(text)
    return bool((YEAR.search(title) or q) and re.search(r"[A-Za-z]{2,}",YEAR.sub("",title)))
def allow_miss(settings,text,kind):
    mode=miss_mode(settings)
    return mode=="all" or (mode=="smart" and identified(text,kind))
