"""Bounded, reviewed FilmBot catalogue corrections. MongoDB only.

A preview stores an exact list of proposed actions and source fingerprints.
Apply/resume serializes writes with the existing catalogue lock. Every file
move is journaled before the write and counts are recomputed, not incremented.
No Telegram media is deleted, and no same-size deduplication is performed.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from html import escape
from pathlib import Path
from collections import defaultdict
from normalize import normalize
from index import film_id
from parse import (_AUDITED_HANDLE, _TECH_TITLE, parse_filename, parse_best,
                   strip_custom_promos, is_junk, VIDEO_EXTS, SUB_EXTS, caption_evidence, strip_audited_prefix, reviewed_followup_prefix)
from store import FileRec, _doc
from film_identity import read_manifest, source_digest, verified_source, MAX_SOURCE_FILES
from film_rules import reviewed_year_alias

log = logging.getLogger(__name__)
STATE = "film-v6-repair"
REDIRECT_PREFIX = "film-v6-retired:"
PAGE_SIZE = 200
PLAN_PREFIX = 'film-v6-plan:'
MAX_GROUPS = 2000000
SUSPICIOUS = r"^(?:@|[\s_]+@|\d{3,4}p(?:$| )|4k(?:$| )|x26[45](?:$| )|h26[45](?:$| )|hevc(?:$| )|web[- ]?dl(?:$| )|bluray(?:$| )|aac(?:$| ))"

def fingerprint(cfg, mappings):
    value = [cfg.get("custom_promos") or [], cfg.get("parser_rules") or {}, bool(cfg.get("index_series")), mappings]
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

TARGETED_SCOPES=("aliases","timestamps","promos","targeted")
IDENTITY_SCOPE="identity-evidence"
REVIEWED_SCOPE="reviewed-catalogue"
# Confirmed mixed uploader-only identity. Never redirect it to one film.
REVIEWED_MIXED_SOURCE="0f5fcacb2d"
REVIEWED_MIXED_TARGETS={"3d47a41ba6":"Krrish 3","daebb24f64":"Percy Jackson Sea Of Monsters"}
REVIEWED_ALIAS_CAPTION_SOURCE="87305ca0e8"
MULTIPART_SCOPE="multipart-archives"
MULTIPART_QUERY=r" part[0-9]+$"
PREFIX_SCOPE="prefix-audit"
HURT_SCOPE="hurt-locker"
LEADING_PROMOS_SCOPE="leading-promos"
LEADING_PROMOS_QUERY=r"^\s*@?(?:BM[ ._-]+Links|CVM|Movies)(?:[ ._\-:|]|$)"
PROMO_FOLLOWUP_SCOPE="promo-followup"
PROMO_FOLLOWUP_QUERY=r"^\s*@?(?:F[ &._]+T|CT(?:™️?|TM)|Cinema[ ._-]+Company|DVDWO(?:RLD)?|RWD|HCF|AM|CW|CB[ ._-]+Netflix|mal[ ._-]+mm|MS[ ._-]+4U|Cinema[ ._-]+(?:World|villa)|Cinemaa[ ._-]+Company|WorldCinemaToday|All[ ._-]+Movies|AMH|MAPTAP|Ccineclub|DVDWOPW|MASHOBUC|MoviesHub|MOLLYWO|Erotic[ ._-]+MM|PM[ ._-]+All|Rated[ ._-]+X|uteam|Colorkannadi[ ._-]+Moviezz|Mammookka[ ._-]+Media|Mc[ ._-]+Moviez|Mollywood[ ._-]+1|Movie[ ._-]+Blasters1)(?:[ ._\-:|]|$)"
PROMO_FOLLOWUP_QUERY=f"(?:{PROMO_FOLLOWUP_QUERY}|^\\s*[1-9]\\d{{0,2}}[ ._-])"
MHJ_PROMO_QUERY=r"^\s*M[ ._-]+HJ(?:[ ._\-:|]|$)"
PROMINENT_SCOPE="prominent-promos"
PROMINENT_QUERY=r"^\s*@?(?:HW|MLM|PM|Moviesz|Trigger|Links)(?:[ ._\-:|]|$)"
PREFIX_SCOPES=(PREFIX_SCOPE,HURT_SCOPE,LEADING_PROMOS_SCOPE,PROMO_FOLLOWUP_SCOPE,PROMINENT_SCOPE)
HURT_SOURCE_IDS=tuple(film_id(normalize(t),y) for t,y in (("Infotainment The Hurt Locker",2008),("GC The Hurt Locker",2008),("Film pok The Hurt Locker",2008),("The Hurt Locker",2009)))
# Candidate source labels observed in live catalogue rows. These are only a
# scan filter; they are NEVER sufficient to authorize a title change.
PREFIX_TITLE_QUERY=r"^(?:@|[|]|The Hurt Locker$|www[ ._-]+[^ ]+|(?:Moviesz|HDT|V|NewRelease|CG|DSG|KDG|OB|Le Mas|TMW CH|Kande76|DVDWO|DVDWORLD|FL|MF|CB|MC|MoviesClub|MW|WML|Movie Fanatics|Vaker Media|CVM|Jesseverse|Troll Movies|Cinema kottaka|Moviez India|Kdash movies|And Flix|Cinimaa In|TR Malayalam|Emp official|Infotainment|GC|Film pok|B|I M D B|Channel|Telegram|Tg|Join|BM Links|Cinema Beacon|Cine Beacon|Film Corner Tg|MOHLK MG|R A R B G|RARBG|Tamilrockers|Tamil|Telugu|Malayalam|Kannada|Hindi|X265|MJ Linkz|Linkz|Links|Mallu Movies|Movies|MC 4U|Mc South|C V|Company|New|Moviez|Team HDT|Movie Bazar|Ali 786|Adult MovieX|MM|FBM|Gx Movies|OMKV Movies|E4E|WMR|CK|CC|MoviezzClub|ML|TM LMO|Cinematic world|Mc Media|Horror Box|Rarefilms|PM Linkz|TamilDubbed|DVDD World|Moviez Time|SF Links|cinemaathattakam chanel|a2z moviez|Movies Trigger|Mallu Rockers|bb movie|Sinhala Movies|CinemaBucket|PM Mallu|ACF movies|mw linkz|mv pd|cb linkz|hezz movies|cb links|pm old|movie collectionx|cinema villa|c4 villa|mmmoviemaniac|cinema petty|mc bollywood|mc linkzz|telugupalaka ht|yt movies|gd cs|f khj|movie fanatics|tamilmv live|cinemagramz new|country fellows|el chats|fp mg|mm all|mt new|pf hw|pm tamil|swm links|uhd moviess)(?:[ ._-]|$))"
PREFIX_TITLE_QUERY=f"(?:{PREFIX_TITLE_QUERY}|{PROMO_FOLLOWUP_QUERY}|{MHJ_PROMO_QUERY}|{PROMINENT_QUERY})"
TARGETED_PATH=Path(__file__).with_name("targeted-movie-repairs.json")

def targeted_rows(scope):
    if scope not in TARGETED_SCOPES: raise ValueError("Unknown targeted scope")
    if TARGETED_PATH.stat().st_size>2*1024*1024: raise ValueError("Targeted manifest exceeds limit")
    obj=json.loads(TARGETED_PATH.read_text(encoding="utf-8"))
    if obj.get("schema")!=1 or not isinstance(obj.get("rows"),list) or len(obj["rows"])>2000:
        raise ValueError("Invalid targeted manifest")
    rows=[]; seen=set()
    for r in obj["rows"]:
        if (r.get("kind") not in TARGETED_SCOPES[:3] or r["uid"] in seen
                or not re.fullmatch(r"[0-9a-f]{10}",r["source"]) or not re.fullmatch(r"[0-9a-f]{10}",r["target"])
                or r["source"]==r["target"] or type(r["year"]) is not int or r["year"]!=r["source_year"]
                or not 1888<=r["year"]<=2100 or not normalize(r["title"])
                or r["caption"] or str(r["ext"]).lower() not in VIDEO_EXTS|SUB_EXTS
                or (r["kind"]=="timestamps" and (r["channel"]!=-1002477052996 or not re.match(r"^1\d{9}[._ -]+\d{1,5}[._ -]+",r["name"])))):
            raise ValueError("Invalid or duplicate targeted evidence")
        seen.add(r["uid"])
        if scope=="targeted" or r["kind"]==scope: rows.append(r)
    sources={r["source"] for r in rows}
    if any(r["target"] in sources for r in rows):
        raise ValueError("Chained targeted mappings are unsafe")
    return rows

def identity_sources(values):
    from repair_jobs import validate_sources
    return validate_sources(values)

def policy_fingerprint(cfg,mappings,scope=None,source_ids=None):
    if scope==REVIEWED_SCOPE:
        return fingerprint(cfg,{"scope":scope,"version":[hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
            for n in ("film_repair.py","parse.py","film_rules.py","film_identity.py","catalogue_visibility.py","catalogue-suppression.json")]})
    if scope==IDENTITY_SCOPE:
        return fingerprint(cfg,{"scope":scope,"sources":identity_sources(source_ids),
            "version":[hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
                       for n in ("film_repair.py","parse.py","film_rules.py","film_identity.py")]})
    if scope in (*PREFIX_SCOPES,MULTIPART_SCOPE) or scope in (None,"all"):
        # A new parser or policy cannot reuse old approval evidence.
        version=[hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),hashlib.sha256(Path(__file__).with_name("parse.py").read_bytes()).hexdigest(),hashlib.sha256(Path(__file__).with_name("film_rules.py").read_bytes()).hexdigest(),hashlib.sha256(Path(__file__).with_name("multipart_release.py").read_bytes()).hexdigest()]
        return fingerprint(cfg,{"scope":scope or "all","version":version,"identity":mappings if scope in (None,"all") else {}})
    if scope not in TARGETED_SCOPES: return fingerprint(cfg,mappings)
    return fingerprint(cfg,{"identity":mappings,"targeted":targeted_rows(scope)})

def targeted_action(source,doc,row):
    """Exact observed file snapshot only. No new title normalization or ingestion rules."""
    if (source.get("locked") or source["_id"]!=row["source"] or source.get("t")!=row["source_title"]
        or source.get("y")!=row["source_year"] or doc.get("f")!=row["source"]
        or doc["_id"]!=row["uid"] or doc.get("n")!=row["name"] or (doc.get("x") or "")!=row["ext"]
        or (doc.get("cap") or "")!=row["caption"] or doc.get("c")!=row["channel"]
        or doc.get("m")!=row["message"] or doc.get("z")!=row["size"]):
        return None
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":row["target"],"title":row["title"],
            "year":row["year"],"require_existing":True}

def same_identity(doc, title, year):
    return bool(doc and normalize(doc.get("t")) == normalize(title) and doc.get("y") == year)

def clean_known_title(title, promos):
    result = strip_audited_prefix(title or "")
    return strip_custom_promos(result, promos)

def proposed_move(source, doc, cfg, mapping=None):
    """Only correct demonstrably polluted title identities or approved exact mappings."""
    promos = cfg.get("custom_promos") or []
    raw = doc.get("n","")
    p = parse_filename(raw, promos=promos, rules=cfg.get("parser_rules"))
    if p.kind == "series":
        return None, "series"
    if is_junk(p.title) or not normalize(p.title) or (p.ext or "").lower() not in VIDEO_EXTS | SUB_EXTS:
        return None, "unreadable_or_nonmedia"
    # Unknown leading handles can swallow title text. Never guess a destination.
    cleaned = clean_known_title(raw, promos)
    if re.match(r"^[\s_]*@", cleaned):
        return None, "unregistered_handle"
    # A plausible explicit conflicting caption must not be silently ignored.
    cap = caption_evidence(doc.get("cap"))
    if cap:
        first = re.sub(r"(?i)^(?:movie(?: name)?|film(?: name)?|title)\s*:\s*", "", cap.splitlines()[0])
        other = parse_filename(first, promos=promos, rules=cfg.get("parser_rules"))
        if (other.year and not is_junk(other.title)
                and (normalize(other.title) != normalize(p.title) or p.year and other.year != p.year)):
            return None, "caption_conflict"
    if mapping:
        if normalize(p.title) != normalize(mapping["title"]) or p.year != mapping["year"]:
            return None, "mapping_evidence_changed"
        title, year = mapping["title"], mapping["year"]
    else:
        old_title, old_year = source.get("t",""), source.get("y")
        stripped = clean_known_title(old_title, promos)
        promo = stripped != old_title and normalize(stripped) == normalize(p.title)
        technical = bool(_TECH_TITLE.fullmatch(old_title.strip()))
        if not (promo or technical):
            if normalize(old_title)==normalize(p.title) and old_year==p.year:
                return None,"same_identity"
            # Individual explicit year correction, not a speculative group merge.
            if not (old_year is None and p.year is not None and normalize(old_title)==normalize(p.title)):
                return None, "unproven_title_change"
        if technical and p.year is None:
            return None, "technical_title_without_year"
        if old_year is not None and p.year != old_year:
            return None, "year_conflict"
        title, year = p.title, p.year
    target = film_id(normalize(title), year)
    if target == source["_id"]:
        return None, "same_identity"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":target,
            "title":title,"year":year,"require_existing":bool(mapping or (source.get("y") is None and normalize(source.get("t"))==normalize(title)))}, None

def proposed_multipart_move(source, doc, cfg):
    """Remove only a legacy RAR volume number from its exact archive identity.

    Without an explicit year, keep the parsed archive stem undated. Never
    assume that e.g. a yearless Joker archive belongs to the 2019 production.
    A dated provider slug additionally requires independent destination video
    evidence; ordinary "Part 2" movie or episode names cannot enter this path.
    """
    from multipart_release import split_part, dated_archive_stem
    raw=doc.get("n") or ""
    part=split_part(raw)
    if (source.get("locked") or source.get("y") is not None
            or doc.get("f")!=source.get("_id") or doc.get("cap")
            or str(doc.get("x") or "").upper() not in ("RAR","SPLIT")
            or not part or part.style!="rar" or not doc.get("z")):
        return None,"multipart_evidence_review"
    suffix=re.search(r"(?i) part([0-9]+)$",source.get("t") or "")
    if (not suffix or int(suffix[1])!=part.number
            or normalize(source["t"][:suffix.start()])!=normalize(part.base)
            or source["_id"]!=film_id(normalize(source["t"]),None)):
        return None,"multipart_source_mismatch"
    if any(ch in part.base for ch in "@[]"):
        return None,"multipart_uploader_review"
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    dated=dated_archive_stem(part)
    if (p.kind!="movie" or is_junk(p.title) or p.ext!="SPLIT"
            or (dated and (normalize(p.title),p.year)!=(normalize(dated[0]),dated[1]))
            or (not dated and (p.year is not None or normalize(p.title)!=normalize(part.base)))):
        return None,"multipart_title_review"
    target=film_id(normalize(p.title),p.year)
    if target==source["_id"]:
        return None,"same_identity"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":target,
            "title":p.title,"year":p.year,"require_existing":bool(dated),
            "require_video_evidence":bool(dated)},None


def proposed_identity_evidence(source,doc,cfg):
    """Selected yearless identity: explicit same-title dated video only."""
    if source.get("locked") or source.get("y") is not None or str(doc.get("x") or "").lower() not in VIDEO_EXTS:
        return None,"not_yearless_video"
    p=parse_filename(doc.get("n",""),promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    if not p.year or normalize(p.title)!=normalize(source.get("t")):
        return None,"explicit_title_year_required"
    a,reason=proposed_move(source,doc,cfg)
    if not a:
        return None,reason
    a["require_existing"]=True
    a["require_video_evidence"]=True
    return a,None

def matching_followup_caption(raw,p,cap,cfg):
    # Do not relax the existing generic prefix rule. Only these newly reviewed
    # uploader forms may use independent explicit agreeing caption evidence.
    if not reviewed_followup_prefix(raw) or len(str(cap))>2048:return False
    lines=[x.strip() for x in str(cap).splitlines() if x.strip()]
    if not 1<=len(lines)<=8:return False
    agreeing=0
    for line in lines:
        # Cosmetic markup around title labels and standalone decorative lines.
        # Preserve a verified compound uploader delimiter (e.g. [HM].Film_pok.).
        if not reviewed_followup_prefix(line):
            line=re.sub(r"^[^\w@]+|[^\w)\]@]+$","",line).strip()
        if not line:continue
        if re.fullmatch(r"(?i)(?:@\w+|(?:https?://)?(?:t\.me|telegram\.me)/[\w+/-]+)",line):continue
        if re.fullmatch(r"(?i)(?:join|subscribe|follow|uploaded by|powered by)\s+@\w+",line):continue
        if re.match(r"(?i)^(?:quality|resolution|source|audio|languages?|codec|size|file size|genre|rating|runtime|duration|imdb|country)\s*:",line):continue
        y=re.fullmatch(r"(?i)(?:year|release year)\s*:\s*(\d{4})",line)
        if y:
            if int(y[1])!=p.year:return False
            continue
        line=re.sub(r"(?i)^(?:movie(?: name| title)?|film(?: name| title)?|file name|filename|title)\s*:\s*","",line)
        alt=parse_filename(line,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
        if alt.kind!="movie" or is_junk(alt.title) or alt.year not in (None,p.year) or normalize(alt.title)!=normalize(p.title):return False
        # A title-only caption can corroborate the title, but only the exact
        # dated filename and existing dated video destination establish year.
        if alt.year is None and normalize(line)!=normalize(p.title):return False
        agreeing+=1
    return agreeing>0

def proposed_reviewed_year_move(source,doc,cfg):
    """One explicit release-year alias; never apply a general +/- one-year rule."""
    alias=reviewed_year_alias(source.get("t"),source.get("y"))
    if not alias or source["_id"]!=film_id(normalize(source.get("t")),source.get("y")):
        return None,"unreviewed_year_alias"
    if source.get("locked") or str(doc.get("x") or "").lower() not in VIDEO_EXTS:
        return None,"caption_extension_or_lock"
    opts={"promos":cfg.get("custom_promos") or [],"rules":cfg.get("parser_rules")}
    p=parse_filename(doc.get("n") or "",**opts)
    if (p.kind!="movie" or is_junk(p.title) or normalize(p.title)!=normalize(alias[0])
            or p.year!=source.get("y") or (p.ext or "").lower() not in VIDEO_EXTS):
        return None,"year_or_media_review"
    if doc.get("cap"):
        cap=str(doc["cap"])
        lines=caption_evidence(cap).splitlines()
        if len(cap)>2048 or not lines:
            return None,"caption_extension_or_lock"
        for line in lines:
            other=parse_filename(re.sub(r"(?i)^(?:movie(?: name| title)?|film(?: name| title)?|file name|filename|title)\s*:\s*","",line),**opts)
            if (other.kind!="movie" or normalize(other.title)!=normalize(alias[0])
                    or other.year!=source.get("y")):
                return None,"caption_extension_or_lock"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":film_id(normalize(alias[0]),alias[1]),
            "title":alias[0],"year":alias[1],"require_existing":True,"require_video_evidence":True},None

def verbatim_filename_caption(raw,caption):
    """The recovery exporter wraps literal filenames in [HM].; not an independent title.

    Require the entire caption to match after removing at most one known wrapper.
    Extra lines, changed years/titles and arbitrary uploader text remain held.
    """
    cap=str(caption or "").strip()
    if not cap or len(cap)>2048 or "\n" in cap or "\r" in cap:
        return False
    cap=re.sub(r"(?i)^\[HM\]\.[ \t]*","",cap,count=1)
    return cap.casefold()==str(raw or "").strip().casefold()


def proposed_reviewed_catalogue_move(source,doc,rule,cfg):
    """A suppression mapping is not by itself move authority. Reprove every file."""
    if source.get("_id")==REVIEWED_MIXED_SOURCE:
        return proposed_reviewed_mixed_move(source,doc,cfg)
    if (not rule or source.get("locked") or source.get("_id")!=rule["source"]
            or source.get("t")!=rule["title"] or source.get("y")!=rule["year"]
            or not 0<source.get("n",0)<=rule.get("max_source_files",0)
            or doc.get("f")!=source["_id"]):
        return None,"reviewed_source_changed"
    raw=doc.get("n") or ""
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    ext=str(doc.get("x") or "").lower()
    if (ext not in VIDEO_EXTS|SUB_EXTS or (p.ext or "").lower()!=ext or p.kind!="movie"
            or is_junk(p.title) or normalize(p.title)!=normalize(rule["target_title"])
            or p.year!=rule["target_year"] or film_id(normalize(p.title),p.year)!=rule["target"]):
        return None,"reviewed_filename_disagrees"
    if doc.get("cap") and not verbatim_filename_caption(raw,doc["cap"]) and not matching_followup_caption(raw,p,doc["cap"],cfg):
        if source["_id"]!=REVIEWED_ALIAS_CAPTION_SOURCE or len(str(doc["cap"]))>2048 or "\n" in doc["cap"] or "\r" in doc["cap"]:
            return None,"reviewed_caption_disagrees"
        alt=parse_filename(doc["cap"],promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
        if alt.kind!="movie" or alt.year!=p.year or normalize(alt.title)!=normalize(p.title):
            return None,"reviewed_caption_disagrees"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":rule["target"],
            "title":rule["target_title"],"year":rule["target_year"],"require_existing":True,
            "require_video_evidence":True,"min_target_files":10},None

def proposed_reviewed_mixed_move(source,doc,cfg):
    """Two confirmed uploader-prefix mistakes; only dated, known destinations."""
    if (source.get("_id")!=REVIEWED_MIXED_SOURCE or source.get("t")!="Mj"
            or source.get("y")!=2013 or source.get("locked") or not 0<source.get("n",0)<=2
            or doc.get("f")!=REVIEWED_MIXED_SOURCE):
        return None,"reviewed_source_changed"
    raw=doc.get("n") or ""
    if not re.match(r"^@Mj_Hevc[ ]+",raw,re.I):
        return None,"reviewed_filename_disagrees"
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    target=film_id(normalize(p.title),p.year)
    ext=str(doc.get("x") or "").lower()
    if (p.kind!="movie" or p.year!=2013 or target not in REVIEWED_MIXED_TARGETS
            or ext not in VIDEO_EXTS or ext!=(p.ext or "").lower()
            or normalize(p.title)!=normalize(REVIEWED_MIXED_TARGETS[target])):
        return None,"reviewed_filename_disagrees"
    if doc.get("cap") and not verbatim_filename_caption(raw,doc["cap"]):
        return None,"reviewed_caption_disagrees"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":target,
            "title":REVIEWED_MIXED_TARGETS[target],"year":2013,"require_existing":True,
            "require_video_evidence":True,"min_target_files":10},None

def proposed_prefix_move(source,doc,cfg):
    """Only an observed removed filename prefix may explain the stored title.
    Explicit dated filename, compatible source year (if known) and an existing
    dated destination; no new identities or inferred years.
    The entire file group must independently agree before previewing any move.
    """
    if reviewed_year_alias(source.get("t"),source.get("y")):
        return proposed_reviewed_year_move(source,doc,cfg)
    raw=doc.get("n") or ""
    cleaned=strip_audited_prefix(raw)
    if cleaned==raw or not cleaned or not raw.endswith(cleaned):
        return None,"no_verified_prefix"
    copied_caption=verbatim_filename_caption(raw,doc.get("cap"))
    if source.get("locked") or (doc.get("cap") and not copied_caption and not reviewed_followup_prefix(raw)) or str(doc.get("x") or "").lower() not in VIDEO_EXTS:
        return None,"caption_extension_or_lock"
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    if p.kind!="movie" or is_junk(p.title) or not p.year or (source.get("y") is not None and p.year!=source.get("y")) or (p.ext or "").lower() not in VIDEO_EXTS:
        return None,"year_or_media_review"
    if doc.get("cap") and not copied_caption and not matching_followup_caption(raw,p,doc["cap"],cfg):
        return None,"caption_extension_or_lock"
    old=normalize(source.get("t")).split(); new=normalize(p.title).split()
    removed=normalize(raw[:-len(cleaned)]).split()
    if not new or len(old)<=len(new) or old[-len(new):]!=new:
        return None,"title_evidence_review"
    pollution=old[:-len(new)]
    if not any(removed[i:i+len(pollution)]==pollution for i in range(len(removed))):
        return None,"title_evidence_review"
    target=film_id(normalize(p.title),p.year)
    if target==source["_id"]:
        return None,"same_identity"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":target,"title":p.title,
            "year":p.year,"require_existing":True,"require_video_evidence":True},None

# Date/metadata-only identities known to contain unrelated films and subtitle
# records. A real numeric movie title is NOT a placeholder merely because it
# is numeric; require explicit observed filename evidence and an existing
# dated video destination for each file. Never redirect such a source group.
_PLACEHOLDER = re.compile(r"^(?:19|20)\d{2}(?: (?:malayalam|tamil|telugu|kannada|hindi|korean|english|subtitles?|subs?|internal|hd|hqhdrip|hdrip|hd rip|dubbed|dubb|webrip|webhd|bluray|x264|x265|hevc|true|720p|1080p))*$",re.I)

def proposed_placeholder_move(source,doc,cfg):
    old=normalize(source.get("t"))
    if (source.get("locked") or source.get("y") is not None or not _PLACEHOLDER.fullmatch(old)
            or source["_id"]!=film_id(old,None)):
        return None,"not_reviewed_placeholder"
    raw=doc.get("n") or "";cleaned=strip_audited_prefix(raw)
    if cleaned==raw or not cleaned or not raw.endswith(cleaned):
        return None,"no_verified_prefix"
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    ext=str(doc.get("x") or "").lower()
    if (ext not in VIDEO_EXTS|SUB_EXTS or ext!=(p.ext or "").lower() or p.kind!="movie"
            or is_junk(p.title) or not p.year or p.year!=int(old[:4]) or normalize(p.title)==old
            or not re.search(r"(?<!\w)"+re.escape(old)+r"(?!\w)",normalize(cleaned))):
        return None,"placeholder_filename_review"
    cap=str(doc.get("cap") or "").strip()
    if cap:
        # Observed [HM]. wrapper around a verbatim filename, or literal copy.
        # Never accept a conflicting independent title/year or generic caption.
        cap=re.sub(r"(?i)^\[HM\]\.[ \t]*","",cap,count=1)
        if cap.casefold()!=raw.strip().casefold():
            return None,"placeholder_caption_review"
    return {"uid":doc["_id"],"digest":source_digest([doc]),"target":film_id(normalize(p.title),p.year),
            "title":p.title,"year":p.year,"require_existing":True,"require_video_evidence":True},None


def proposed_placeholder_or_year_move(source,doc,cfg):
    action,reason=proposed_placeholder_move(source,doc,cfg)
    if action:
        return action,reason
    # Preserve ordinary date completion for real number-titled movies, e.g.
    # 2012 (2009). Such a file does not meet mixed-placeholder proof.
    p=parse_filename(doc.get("n") or "",promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    if normalize(p.title)==normalize(source.get("t")) and p.year:
        return proposed_move(source,doc,cfg)
    return None,reason


def needs_strict_prefix(source,doc,cfg):
    """Keep newly audited prefix evidence under complete-group proof even in 'all'.

    Technical-only placeholders and same-title year completion remain in the
    older general policy. Explicit reviewed aliases never use general fallback.
    A filename with a recognised uploader but an already correct title is not
    a prefix repair candidate.
    """
    if reviewed_year_alias(source.get("t"),source.get("y")):
        return True
    raw=doc.get("n") or ""
    if (_TECH_TITLE.fullmatch(str(source.get("t") or "").strip())
            or (source.get("y") is None and _PLACEHOLDER.fullmatch(normalize(source.get("t"))))):
        return False
    if strip_audited_prefix(raw)==raw:
        return False
    p=parse_filename(raw,promos=cfg.get("custom_promos") or [],rules=cfg.get("parser_rules"))
    return normalize(p.title)!=normalize(source.get("t"))


def redirect_destination(source, files, actions, mapping, promos):
    # Only redirect a complete, single, demonstrably same-title identity.
    if not files or len(files) != len(actions) or len({x["target"] for x in actions}) != 1:
        return None
    a = actions[0]
    if mapping:
        return a["target"] if a["target"] == mapping["target"] else None
    if source.get("y") is None and a["year"] is not None and normalize(source.get("t"))==normalize(a["title"]):
        return a["target"]
    stripped = clean_known_title(source.get("t",""),promos)
    if (stripped != source.get("t") and normalize(stripped) == normalize(a["title"])
            and source.get("y") == a["year"]):
        return a["target"]
    return None

async def load_redirects(ctx):
    if not hasattr(ctx.store,"db"):
        return
    rows = {}
    async for d in ctx.store.db.settings.find({"_id":{"$regex":"^"+REDIRECT_PREFIX},"target":{"$type":"string"}},
                                              {"target":1}).limit(MAX_GROUPS+1):
        a,b=d["_id"][len(REDIRECT_PREFIX):],d["target"]
        if re.fullmatch(r"[0-9a-f]{10}",a) and re.fullmatch(r"[0-9a-f]{10}",b) and a!=b:
            rows[a]=b
    if len(rows)>MAX_GROUPS:
        raise ValueError("Too many FilmBot redirects; review before startup")
    ctx.index.load_redirects(rows)
    ctx.retired_index_links = dict(rows)
    pending=await ctx.store.db.settings.find_one({"_id":STATE},{"status":1})
    ctx.filmrepair_preserve=bool(pending and pending.get("status") in ("applying","paused"))

async def save(db, plan):
    await db.settings.replace_one({"_id":STATE},{"_id":STATE,**plan},upsert=True)

async def checkpoint(db, plan):
    fields = ("status","pos","item","started","pending","group_applied","applied","held","page","checked","files","skips","proposed","reasons","group_count","cursor","phase")
    fields = tuple(k for k in fields if k in plan)
    r = await db.settings.update_one({"_id":STATE,"token":plan["token"]},
                                      {"$set":{k:plan[k] for k in fields}})
    if r.matched_count != 1:
        raise RuntimeError("Film repair checkpoint changed")

async def state(db):
    d = await db.settings.find_one({"_id":STATE})
    if d:
        d.pop("_id",None)
    return d

async def target_valid(db, a, *, require_existing=False):
    d = await db.films.find_one({"_id":a["target"]})
    if not d:
        return not require_existing
    if d.get("locked") or not same_identity(d,a["title"],a["year"]) or d.get("n",0)<a.get("min_target_files",0):
        return False
    if a.get("require_video_evidence"):
        if not d.get("n",0): return False
        rows=db.files.find({"f":a["target"],"x":{"$in":sorted(VIDEO_EXTS|{e.upper() for e in VIDEO_EXTS})}},{"n":1,"x":1}).limit(24)
        async for row in rows:
            p=parse_filename(row.get("n",""))
            if p.kind=="movie" and p.year==a["year"] and normalize(p.title)==normalize(a["title"]):
                return True
        return False
    return True

async def sync_count(ctx, fid):
    """Exact recount makes retry after any interrupted write idempotent."""
    db=ctx.store.db
    n=await db.files.count_documents({"f":fid})
    d=await db.films.find_one({"_id":fid})
    if not d:
        if n:
            raise RuntimeError("Missing destination film; repair journal retained")
        ctx.index.remove_film(fid)
        ctx.variant_cache.invalidate(fid)
        return
    await db.films.update_one({"_id":fid},{"$set":{"n":n}})
    await asyncio.to_thread(ctx.index.refresh_film,fid,d["t"],d.get("y"),n,d.get("h",0),d.get("a",[]))
    ctx.variant_cache.invalidate(fid)

async def ensure_target(db, a, ts):
    if a.get("require_video_evidence"):
        if not await target_valid(db,a,require_existing=True):
            raise RuntimeError("Verified destination changed; no new identity created")
        return
    await db.films.update_one({"_id":a["target"]},{"$setOnInsert":{
        "t":a["title"],"y":a["year"],"n":0,"h":0,"a":[],"ts":ts or int(time.time())}},upsert=True)
    if not await target_valid(db,a,require_existing=True):
        raise RuntimeError("Destination changed or locked")

async def skip_action(ctx, client, d, cfg):
    """Inspect only promising retained unreadable records; fetch metadata, never video."""
    from handlers import _media_of
    promos=cfg.get("custom_promos") or []
    preliminary=parse_filename(d.get("n",""),promos=promos,rules=cfg.get("parser_rules"))
    if is_junk(preliminary.title) or preliminary.kind=="series" or preliminary.year is None:
        return None
    try:
        msg=await asyncio.wait_for(client.get_messages(d["c"],d["m"]),timeout=20)
    except Exception:
        return None
    if not msg or getattr(msg,"empty",False):
        return None
    media,ext=_media_of(msg)
    if not media or media.file_unique_id!=d["_id"] or msg.chat.id!=d["c"] or msg.id!=d["m"]:
        return None
    raw=getattr(media,"file_name",None) or ""
    p=parse_best(raw,getattr(msg,"caption",None),promos=promos,rules=cfg.get("parser_rules"))
    explicit=parse_filename(raw,promos=promos,rules=cfg.get("parser_rules"))
    if (p.kind!="movie" or explicit.kind!="movie" or is_junk(p.title) or not normalize(p.title)
            or not explicit.year or p.year!=explicit.year or normalize(p.title)!=normalize(explicit.title)
            or (p.ext or ext or "").lower() not in VIDEO_EXTS|SUB_EXTS
            or re.match(r"^[\s_]*@",clean_known_title(raw,promos))):
        return None
    fid=film_id(normalize(p.title),p.year)
    rec=FileRec(d["_id"],fid,d["c"],d["m"],media.file_size or d.get("z",0),p.resolution,
                p.source,p.languages,raw[:255],p.codec,p.group,p.tags,p.ext or ext,
                caption_evidence(getattr(msg,"caption",None)))
    a={"uid":d["_id"],"target":fid,"title":p.title,"year":p.year,"doc":_doc(rec),
       "skip":{"_id":d["_id"],"k":"unreadable","n":d.get("n"),"c":d["c"],"m":d["m"],"t":d.get("t")}}
    if not await target_valid(ctx.store.db,a) or await ctx.store.get_file(rec.uid) or await ctx.store.existing_lookalike(rec):
        return None
    return a

async def plan_group(db,plan,group):
    """One durable document per source/page; no single BSON plan size ceiling."""
    seq=plan["group_count"]
    await db.settings.replace_one({"_id":f"{PLAN_PREFIX}{plan['token']}:{seq:09d}"},
                                  {"_id":f"{PLAN_PREFIX}{plan['token']}:{seq:09d}","group":group},
                                  upsert=True)
    plan["group_count"]+=1
    plan["proposed"]+=len(group["actions"])

async def get_group(db,plan,seq):
    if "groups" in plan:  # compatibility with pre-release plans
        return plan["groups"][seq]
    row=await db.settings.find_one({"_id":f"{PLAN_PREFIX}{plan['token']}:{seq:09d}"})
    if not row:
        raise RuntimeError("Missing repair plan group")
    return row["group"]

def group_count(plan):
    return plan.get("group_count",len(plan.get("groups",[])))

async def clear_plan(db,plan):
    if plan:
        await db.settings.delete_many({"_id":{"$regex":"^"+re.escape(PLAN_PREFIX+plan["token"]+":")}})
    await db.settings.delete_one({"_id":STATE})

async def preview(ctx,client,cfg,mappings,status,plan=None,scope=None,source_ids=None):
    db=ctx.store.db
    from handlers import _edit
    if plan is None:
        plan={"token":secrets.token_hex(8),"status":"scanning","config":policy_fingerprint(cfg,mappings,scope,source_ids),
              "scope":scope or "all",
              "group_count":0,"pos":0,"item":0,"started":False,"pending":False,
              "group_applied":0,"applied":0,"held":0,"checked":0,"files":0,"skips":0,
              "proposed":0,"reasons":{},"cursor":None,"phase":"films"}
        if scope==IDENTITY_SCOPE: plan["source_ids"]=identity_sources(source_ids)
        await save(db,plan)
    subset=plan.get("scope")==IDENTITY_SCOPE
    reviewed_only=plan.get("scope")==REVIEWED_SCOPE
    if reviewed_only:
        from catalogue_visibility import load_rules
        reviewed_rules=load_rules()
    else: reviewed_rules={}
    prefix_only=plan.get("scope") in PREFIX_SCOPES
    multipart_only=plan.get("scope")==MULTIPART_SCOPE
    plan["status"]="scanning"
    await checkpoint(db,plan)
    def hold(reason,n=1):
        plan["reasons"][reason]=plan["reasons"].get(reason,0)+n
    last_progress=time.monotonic()
    async def progress():
        nonlocal last_progress
        if time.monotonic()-last_progress>=5:
            try: await _edit(status,summary(plan),None)
            except Exception: log.warning("Repair progress message unavailable")
            last_progress=time.monotonic()
    # Keyset scan every film identity, including ordinary titles. A single
    # approval covers all stored action groups, with no global action cap.
    # Fetch file metadata in batches for the page, avoiding one Atlas query
    # per healthy title. Oversized identities get their own streamed scan.
    while plan["phase"]=="films":
        if getattr(ctx,"filmrepair_stop",False):
            plan["status"]="scan_paused"; await checkpoint(db,plan); return plan
        query={"_id":{"$gt":plan["cursor"]}} if plan["cursor"] is not None else {}
        if subset:
            query["_id"]={"$in":identity_sources(plan.get("source_ids")),**query.get("_id",{})}
        elif reviewed_only:
            query["_id"]={"$in":[*reviewed_rules,REVIEWED_MIXED_SOURCE],**query.get("_id",{})}
        elif multipart_only:
            query["t"]={"$regex":MULTIPART_QUERY,"$options":"i"}
            query["y"]=None
        elif plan.get("scope")==HURT_SCOPE:
            query["_id"]={"$in":list(HURT_SOURCE_IDS),**query.get("_id",{})}
        elif plan.get("scope")==LEADING_PROMOS_SCOPE:
            query["t"]={"$regex":LEADING_PROMOS_QUERY,"$options":"i"}
        elif plan.get("scope")==PROMO_FOLLOWUP_SCOPE:
            # Most M HJ identities are undated TV episodes, not film repair
            # candidates. Only existing dated identities enter this preview.
            query["$or"]=[{"t":{"$regex":PROMO_FOLLOWUP_QUERY,"$options":"i"}},
                          {"t":{"$regex":MHJ_PROMO_QUERY,"$options":"i"},"y":{"$type":"number"}}]
        elif plan.get("scope")==PROMINENT_SCOPE:
            query["t"]={"$regex":PROMINENT_QUERY,"$options":"i"}
        elif prefix_only: query["t"]={"$regex":PREFIX_TITLE_QUERY,"$options":"i"}
        sources=[d async for d in db.films.find(query).sort("_id",1).limit(PAGE_SIZE)]
        if not sources:
            plan["phase"]="done" if prefix_only or subset or multipart_only or reviewed_only else "skips"; plan["cursor"]=None; await checkpoint(db,plan); break
        small=[d["_id"] for d in sources if 0<d.get("n",0)<=MAX_SOURCE_FILES and not d.get("locked")]
        by_source={}
        # Bound actual fetched records independently of stored counters.
        # Limit each subpage's expected total before querying.
        chunk=[]; expected=0
        async def fetch_chunk(ids):
            if not ids: return
            rows=[d async for d in db.files.find({"f":{"$in":ids}}).limit(10001)]
            if len(rows)>10000:
                return
            for d in rows: by_source.setdefault(d["f"],[]).append(d)
        for src in sources:
            if src["_id"] not in small: continue
            if expected+src["n"]>2000:
                await fetch_chunk(chunk); chunk=[]; expected=0
            chunk.append(src["_id"]); expected+=src["n"]
        await fetch_chunk(chunk)
        committed_groups=plan["group_count"]
        for source in sources:
            if getattr(ctx,"filmrepair_stop",False):
                plan["status"]="scan_paused"; await checkpoint(db,plan); return plan
            plan["checked"]+=1
            sid=source["_id"]
            mapping=None if prefix_only or subset or multipart_only or reviewed_only else mappings.get(sid)
            if source.get("locked"):
                hold("locked",max(1,source.get("n",1)))
            elif source.get("n",0)>MAX_SOURCE_FILES:
                # Large suspicious identities are processed in independent
                # file pages. Never infer a whole-identity redirect from a subset.
                # Approved mappings are deliberately bounded by manifest policy.
                if prefix_only or subset or multipart_only or reviewed_only:
                    hold("multipart_source_limit" if multipart_only else "prefix_source_limit" if prefix_only else "identity_source_limit",source["n"])
                    plan["files"]+=source["n"]
                elif mapping:
                    hold("manifest_source_limit",source["n"])
                    plan["files"]+=source["n"]
                else:
                    cursor=None
                    while True:
                        q={"f":sid}
                        if cursor is not None: q["_id"]={"$gt":cursor}
                        files=[d async for d in db.files.find(q).sort("_id",1).limit(MAX_SOURCE_FILES)]
                        if not files: break
                        plan["files"]+=len(files)
                        found=[]
                        for d in files:
                            if needs_strict_prefix(source,d,cfg):
                                hold("prefix_source_limit"); continue
                            if source.get("y") is None and _PLACEHOLDER.fullmatch(normalize(source.get("t"))):
                                action,reason=proposed_placeholder_or_year_move(source,d,cfg)
                            else: action,reason=proposed_move(source,d,cfg)
                            if action and await target_valid(db,action,require_existing=action.get("require_existing",False)): found.append(action)
                            elif action: hold("target_conflict")
                            elif reason!="same_identity": hold(reason)
                        if found:
                            await plan_group(db,plan,{"source":{"_id":sid,"t":source["t"],"y":source.get("y")},
                                "digest":None,"actions":found,"redirect":None,"all_files":False})
                        cursor=files[-1]["_id"]
                    # No retirement/redirect for oversized mixed identities.
            else:
                files=by_source.get(sid,[])
                plan["files"]+=len(files)
                if not files or len(files)!=source.get("n"):
                    hold("count_changed")
                else:
                    valid=True
                    if mapping:
                        target=await db.films.find_one({"_id":mapping["target"]})
                        target_files=[d async for d in db.files.find({"f":mapping["target"]}).limit(MAX_SOURCE_FILES)]
                        valid=verified_source(mapping,source,target,files,target_files,cfg.get("custom_promos") or [])
                    if not valid:
                        hold("manifest_evidence_changed",len(files))
                    else:
                        found=[]
                        # A verified manifest retains its existing priority. For all other
                        # dated audited prefixes, require the same complete-group evidence
                        # as the explicit scoped repair, with no fallback to general rules.
                        strict_group=prefix_only or multipart_only or reviewed_only or (not subset and not mapping and any(needs_strict_prefix(source,d,cfg) for d in files))
                        placeholder=not prefix_only and not mapping and source.get("y") is None and bool(_PLACEHOLDER.fullmatch(normalize(source.get("t"))))
                        for d in files:
                            if reviewed_only: action,reason=proposed_reviewed_catalogue_move(source,d,reviewed_rules.get(sid),cfg)
                            elif subset: action,reason=proposed_identity_evidence(source,d,cfg)
                            elif multipart_only: action,reason=proposed_multipart_move(source,d,cfg)
                            elif strict_group: action,reason=proposed_prefix_move(source,d,cfg)
                            elif placeholder: action,reason=proposed_placeholder_or_year_move(source,d,cfg)
                            else: action,reason=proposed_move(source,d,cfg,mapping)
                            if not action:
                                if reason!="same_identity": hold(reason)
                                continue
                            if not await target_valid(db,action,require_existing=action.get("require_existing",False)):
                                hold("target_conflict"); continue
                            found.append(action)
                        if strict_group and found and (len(found)!=len(files) or (len({a["target"] for a in found})!=1 and not (reviewed_only and sid==REVIEWED_MIXED_SOURCE)) or (reviewed_only and not any(str(d.get("x") or "").lower() in VIDEO_EXTS for d in files))):
                            hold("incomplete_or_disagreeing_source",len(found)); found=[]
                        if found:
                            await plan_group(db,plan,{"source":{"_id":sid,"t":source["t"],"y":source.get("y")},
                                "digest":source_digest(files),"actions":found,
                                "redirect":None if reviewed_only and sid==REVIEWED_MIXED_SOURCE else found[0]["target"] if strict_group else None if placeholder and any(a.get("require_video_evidence") for a in found) else redirect_destination(source,files,found,mapping,cfg.get("custom_promos") or []),
                                "all_files":len(found)==len(files)})
            plan["cursor"]=sid
            if plan["group_count"] != committed_groups:
                await checkpoint(db,plan)
                committed_groups=plan["group_count"]
            await progress()
        await checkpoint(db,plan)
        await asyncio.sleep(0)
    while plan["phase"]=="skips":
        if getattr(ctx,"filmrepair_stop",False):
            plan["status"]="scan_paused"; await checkpoint(db,plan); return plan
        q={"k":"unreadable"}
        if plan["cursor"] is not None: q["_id"]={"$gt":plan["cursor"]}
        rows=[d async for d in db.skips.find(q).sort("_id",1).limit(PAGE_SIZE)]
        if not rows:
            plan["phase"]="done"; break
        for d in rows:
            if getattr(ctx,"filmrepair_stop",False):
                plan["status"]="scan_paused"; await checkpoint(db,plan); return plan
            plan["skips"]+=1
            action=await skip_action(ctx,client,d,cfg)
            if action: await plan_group(db,plan,{"source":None,"actions":[action]})
            else: hold("skip_unresolved")
            plan["cursor"]=d["_id"]
            await checkpoint(db,plan)
            await progress()
    plan["status"]="preview"; await checkpoint(db,plan)
    return plan

async def preview_targeted(ctx,cfg,mappings,scope,plan=None):
    db=ctx.store.db
    entries=defaultdict(dict)
    for row in targeted_rows(scope): entries[row["source"]][row["uid"]]=row
    if plan is None:
        plan={"token":secrets.token_hex(8),"status":"scanning","config":policy_fingerprint(cfg,mappings,scope),
              "scope":scope,"group_count":0,"pos":0,"item":0,"started":False,"pending":False,
              "group_applied":0,"applied":0,"held":0,"checked":0,"files":0,"skips":0,
              "proposed":0,"reasons":{},"cursor":None,"phase":"targeted"}
        await save(db,plan)
    plan["status"]="scanning"; await checkpoint(db,plan)
    def hold(k,n=1): plan["reasons"][k]=plan["reasons"].get(k,0)+n
    for sid, evidence in sorted(entries.items()):
        if plan["cursor"] is not None and sid<=plan["cursor"]: continue
        if getattr(ctx,"filmrepair_stop",False):
            plan["status"]="scan_paused"; await checkpoint(db,plan); return plan
        source=await db.films.find_one({"_id":sid})
        plan["checked"]+=1
        if not source or source.get("locked"):
            hold("missing_or_locked_source",len(evidence))
        else:
            files=[d async for d in db.files.find({"f":sid}).limit(MAX_SOURCE_FILES+1)]
            plan["files"]+=len(files)
            if len(files)>MAX_SOURCE_FILES or len(files)!=source.get("n"):
                hold("source_count_changed",len(evidence))
            else:
                actions=[]
                for d in files:
                    row=evidence.get(d["_id"])
                    if row is None: continue
                    a=targeted_action(source,d,row)
                    if not a: hold("evidence_changed")
                    elif not await target_valid(db,a,require_existing=True): hold("target_conflict")
                    else: actions.append(a)
                hold("no_longer_at_source",len(set(evidence)-{d["_id"] for d in files}))
                if actions:
                    complete=len(files)==len(actions)
                    dests={a["target"] for a in actions}
                    await plan_group(db,plan,{"source":{"_id":sid,"t":source["t"],"y":source.get("y")},
                        "digest":source_digest(files),"actions":actions,"all_files":complete,
                        "redirect":next(iter(dests)) if complete and len(dests)==1 else None})
        plan["cursor"]=sid; await checkpoint(db,plan)
    plan["phase"]="done"; plan["status"]="preview"; await checkpoint(db,plan)
    return plan

async def apply_move(ctx,group,a,pending):
    db=ctx.store.db; s=group["source"]; source=s["_id"]
    current=await db.files.find_one({"_id":a["uid"]})
    # Recover after the write but before recount/checkpoint. Never repeat increments.
    if pending and current and current.get("f")==a["target"] and source_digest([current])==a["digest"]:
        await sync_count(ctx,a["target"]); await sync_count(ctx,source); return True
    live=await db.films.find_one({"_id":source})
    if (not current or current.get("f")!=source or source_digest([current])!=a["digest"]
            or not same_identity(live,s["t"],s.get("y")) or live.get("locked")
            or not await target_valid(db,a,require_existing=a.get("require_existing",False))):
        if pending:
            await sync_count(ctx,source)
            await sync_count(ctx,a["target"])
        return False
    await ensure_target(db,a,live.get("ts"))
    r=await db.files.update_one({"_id":a["uid"],"f":source,"n":current.get("n"),
                                 "c":current.get("c"),"m":current.get("m"),"z":current.get("z"),
                                 "cap":current.get("cap"),"x":current.get("x")},
                                {"$set":{"f":a["target"]}})
    if r.matched_count!=1:
        raise RuntimeError("File changed during write; resume journal")
    await sync_count(ctx,a["target"]); await sync_count(ctx,source)
    return True

async def apply_skip(ctx,client,a,cfg,pending):
    db=ctx.store.db
    current=await db.files.find_one({"_id":a["uid"]})
    if pending and current and all(current.get(k)==v for k,v in a["doc"].items()):
        await sync_count(ctx,a["target"])
        await db.skips.delete_one(a["skip"])
        return True
    skip=await db.skips.find_one(a["skip"])
    if current or not skip or not await target_valid(db,a):
        return False
    fresh=await skip_action(ctx,client,skip,cfg)
    if fresh!=a:
        return False
    await ensure_target(db,a,None)
    await db.files.insert_one({"_id":a["uid"],**a["doc"]})
    await sync_count(ctx,a["target"])
    await db.skips.delete_one(a["skip"])
    return True

async def retire(ctx, group):
    """Archive emptied source metadata before deletion; redirect only unambiguous identities."""
    db=ctx.store.db; source=group["source"]["_id"]
    if await db.files.find_one({"f":source},{"_id":1}):
        return
    live=await db.films.find_one({"_id":source})
    archive_id=REDIRECT_PREFIX+source
    existing=await db.settings.find_one({"_id":archive_id})
    if live and (live.get("locked") or not same_identity(live,group["source"]["t"],group["source"].get("y"))):
        return
    if not live and not existing:
        return
    target=group.get("redirect")
    if target and not await db.files.find_one({"f":target},{"_id":1}):
        target=None
    if existing and existing.get("target") != target:
        # A revived identity may no longer represent the historical redirect.
        # Keep it hidden at count zero rather than rewrite an older link.
        return
    if live:
        await db.settings.update_one({"_id":archive_id},{"$setOnInsert":{"original":live,"target":target,
                                            "created":int(time.time())}},upsert=True)
        await db.films.delete_one({"_id":source,"locked":{"$ne":True},"n":0})
    if not await db.films.find_one({"_id":source},{"_id":1}):
        ctx.index.remove_film(source)
        archive=await db.settings.find_one({"_id":archive_id})
        if archive and archive.get("target"):
            ctx.index.add_redirect(source,archive["target"])
            if not hasattr(ctx, "retired_index_links"):
                ctx.retired_index_links = {}
            ctx.retired_index_links[source] = archive["target"]
        ctx.variant_cache.invalidate(source)

def summary(plan):
    reasons=", ".join(f"{escape(k)}: {v:,}" for k,v in sorted(plan.get("reasons",{}).items()))
    lines=[f"<b>Film repair — {escape(plan.get('scope','all'))} · {escape(plan['status'])}</b>",
           f"Identities checked {plan['checked']:,} · files sampled {plan['files']:,} · skips checked {plan['skips']:,}",
           f"Proposed {plan['proposed']:,} · applied {plan['applied']:,} · held on apply {plan['held']:,}",
           f"Groups {plan['pos']:,}/{group_count(plan):,} · pending write: {'yes' if plan['pending'] else 'no'}"]
    if reasons: lines.append("Preview held: "+reasons[:1000])
    if plan["status"]=="preview":
        for group in plan.get("groups",[])[:6]:
            a=group["actions"][0]; before=group["source"]["t"] if group["source"] else "Unreadable skip"
            lines.append(f"{escape(before[:60])} → {escape(a['title'][:60])} ({a['year'] or '-'}) · {len(group['actions'])} files")
        if plan["proposed"]: lines.append(f"Approve exact preview: <code>/filmrepair apply {plan['token']}</code>")
        lines.append("Review exact proposed moves: /filmrepair review 1 · /filmrepair discard")
        lines.append("No catalogue writes during preview.")
    elif plan["status"] in ("scanning","scan_paused"):
        lines.append("/filmrepair stop · /filmrepair resume")
    elif plan["status"] in ("applying","paused"):
        lines.append("/filmrepair stop · /filmrepair resume · /filmrepair cancel (after safe stop)")
    return "\n".join(lines)

async def run_apply(ctx,client,plan,cfg,status):
    from handlers import _edit
    db=ctx.store.db
    while plan["pos"]<group_count(plan):
        if getattr(ctx,"filmrepair_stop",False):
            plan["status"]="paused"; await checkpoint(db,plan); return
        group=await get_group(db,plan,plan["pos"])
        async with ctx.catalogue_lock:
            if not plan["started"]:
                if group["source"]:
                    s=group["source"]
                    live=await db.films.find_one({"_id":s["_id"]})
                    rows=[d async for d in db.files.find({"f":s["_id"]}).limit(MAX_SOURCE_FILES+1)] if group["digest"] is not None else []
                    if (not same_identity(live,s["t"],s.get("y")) or live.get("locked")
                            or (group["digest"] is not None and (len(rows)>MAX_SOURCE_FILES or source_digest(rows)!=group["digest"]))):
                        plan["held"]+=len(group["actions"]); plan["pos"]+=1; await checkpoint(db,plan); continue
                if (plan.get("scope") in PREFIX_SCOPES or (group.get("redirect") and group["actions"][0].get("require_video_evidence"))) and not await target_valid(db,group["actions"][0],require_existing=True):
                    plan["held"]+=len(group["actions"]); plan["pos"]+=1; await checkpoint(db,plan); continue
                plan["started"]=True; await checkpoint(db,plan)
            if plan["item"]<len(group["actions"]):
                a=group["actions"][plan["item"]]; was_pending=plan["pending"]
                plan["pending"]=True; await checkpoint(db,plan)
                ok=await (apply_move(ctx,group,a,was_pending) if group["source"] else apply_skip(ctx,client,a,cfg,was_pending))
                plan["applied" if ok else "held"]+=1
                plan["group_applied"]+=int(ok)
                plan["item"]+=1; plan["pending"]=False; await checkpoint(db,plan)
            else:
                if group["source"] and group.get("all_files") and plan["group_applied"]==len(group["actions"]):
                    await retire(ctx,group)
                plan["pos"]+=1; plan["item"]=0; plan["started"]=False; plan["group_applied"]=0
                await checkpoint(db,plan)
        if (plan["applied"]+plan["held"])%20==0:
            try: await _edit(status,summary(plan),None)
            except Exception: log.warning("Repair progress message unavailable")
        await asyncio.sleep(.02)
    plan["status"]="complete"; await checkpoint(db,plan)
    ctx.filmrepair_preserve=False

async def command(ctx,client,args,say,*,expected_plan=None):
    from handlers import _edit
    action=args[0].lower() if args else "status"
    if action=="all":
        if len(args)!=1:
            await say("Usage: /filmrepair all (full catalogue preview)."); return
        action="preview"
    if not hasattr(ctx.store,"db"):
        await say("Film repair requires MongoStore."); return
    db=ctx.store.db
    if action=="stop":
        if ctx.maintenance=="filmrepair":
            ctx.filmrepair_stop=True; await say("Stop requested; current item will finish.")
        else: await say("No film repair running.")
        return
    if action=="identitymap":
        try: await say(f"Verified movie mappings: {len(read_manifest()):,}. No external requests by the bot.")
        except ValueError as e: await say(escape(str(e)))
        return
    plan=await state(db)
    if expected_plan is not None and expected_plan != ((plan.get("token"),plan.get("status")) if plan else (None,None)):
        await say("Repair plan changed; review current status before retrying."); return
    if action=="status":
        await say(summary(plan) if plan else "No film repair plan. /filmrepair all · /filmrepair identitymap")
        return
    if action=="review":
        if not plan:
            await say("No film repair preview."); return
        try: page=max(1,int(args[1])) if len(args)>1 else 1
        except ValueError:
            await say("Usage: /filmrepair review PAGE"); return
        total=plan["proposed"]; start=(page-1)*10; rows=[]; i=0
        for seq in range(group_count(plan)):
            if i>=start+10: break
            group=await get_group(db,plan,seq)
            before=group["source"]["t"] if group["source"] else "Unreadable skip"
            for a in group["actions"]:
                if start<=i<start+10:
                    rows.append(f"{i+1}. <code>{escape(a['uid'][:80])}</code>\n{escape(before[:65])} → {escape(a['title'][:65])} ({a['year'] or '-'})")
                i+=1
        await say(f"<b>Proposed actions {start+1}–{min(start+10,total)} of {total:,}</b>\n"+("\n".join(rows) or "No actions on this page."))
        return
    if ctx.maintenance or ctx.index_job or not ctx.ready:
        await say("Another job is running or startup is incomplete."); return
    if action=="cancel":
        if not plan or plan["status"] not in ("applying","paused") or plan["pending"]:
            await say("Only a stopped approved repair with no pending write can be cancelled. Resume a pending write first."); return
        plan["status"]="cancelled"; await checkpoint(db,plan)
        ctx.filmrepair_preserve=False
        await say("Cancelled. Previously committed repairs remain; cancellation is not undo."); return
    if action=="discard":
        if plan and plan["pending"]:
            await say("Pending write must be recovered with /filmrepair resume."); return
        if plan and plan["status"] in ("applying","paused"):
            await say("Approved job cannot be discarded; resume to finish safely."); return
        await clear_plan(db,plan); await say("Preview discarded."); return
    if action=="audit":
        status=await say("Checking catalogue version counts and orphan references (read-only)…")
        try:
            pipeline=[{"$group":{"_id":"$f","actual":{"$sum":1}}},
                {"$lookup":{"from":"films","localField":"_id","foreignField":"_id","as":"film"}},
                {"$project":{"actual":1,"exists":{"$size":"$film"},"stored":{"$arrayElemAt":["$film.n",0]}}},
                {"$group":{"_id":{"$switch":{"branches":[
                    {"case":{"$eq":["$exists",0]},"then":"orphan"},
                    {"case":{"$eq":["$actual","$stored"]},"then":"matching"}],"default":"mismatch"}},
                    "identities":{"$sum":1},"files":{"$sum":"$actual"}}}]
            cursor=await db.files.aggregate(pipeline,maxTimeMS=120000)
            rows={r["_id"]:r async for r in cursor}
            films=await db.films.count_documents({},maxTimeMS=120000)
            populated=rows.get("matching",{}).get("identities",0)+rows.get("mismatch",{}).get("identities",0)
            await _edit(status,f"<b>Catalogue integrity audit</b>\nFilm identities: {films:,}\n"
                +f"Indexed files: {sum(r['files'] for r in rows.values()):,}\n"
                +f"Orphan files: {rows.get('orphan',{}).get('files',0):,}\n"
                +f"Version count mismatches: {rows.get('mismatch',{}).get('identities',0):,}\n"
                +f"Identities without indexed files: {max(0,films-populated):,}\n"
                +"Read-only; live ingestion can change counts between queries. No title accuracy guarantee.",None)
        except Exception:
            log.exception("Catalogue audit failed")
            await _edit(status,"Catalogue audit could not complete. No writes performed.",None)
        return
    if action not in ("preview","apply","resume",IDENTITY_SCOPE,MULTIPART_SCOPE,REVIEWED_SCOPE,*PREFIX_SCOPES,*TARGETED_SCOPES):
        await say("/filmrepair targeted · /filmrepair aliases · /filmrepair timestamps · /filmrepair promos · /filmrepair prefix-audit · /filmrepair leading-promos · /filmrepair promo-followup · /filmrepair prominent-promos · /filmrepair multipart-archives · /filmrepair reviewed-catalogue · /filmrepair hurt-locker · /filmrepair all · /filmrepair apply TOKEN · /filmrepair resume · /filmrepair status · /filmrepair stop · /filmrepair discard"); return
    source_ids=None
    if action==IDENTITY_SCOPE:
        try: source_ids=identity_sources(args[1:])
        except ValueError as e:
            await say(escape(str(e))); return
    ctx.maintenance="filmrepair"; ctx.filmrepair_stop=False
    try:
        cfg=await ctx.store.settings(); mappings=read_manifest()
        if action in ("preview",IDENTITY_SCOPE,MULTIPART_SCOPE,REVIEWED_SCOPE,*PREFIX_SCOPES) or action in TARGETED_SCOPES:
            if plan and plan["status"] in ("applying","paused"):
                await say("Existing approved repair; /filmrepair resume first."); return
            await clear_plan(db,plan)
            status=await say("Preparing targeted evidence preview…" if action in TARGETED_SCOPES else "Preparing full catalogue preview…")
            plan=await preview_targeted(ctx,cfg,mappings,action) if action in TARGETED_SCOPES else await preview(ctx,client,cfg,mappings,status,scope=action if action in (*PREFIX_SCOPES,IDENTITY_SCOPE,MULTIPART_SCOPE,REVIEWED_SCOPE) else None,source_ids=source_ids)
            await _edit(status,summary(plan),None); return
        if action=="resume" and plan and plan["status"] in ("scanning","scan_paused"):
            if plan["config"]!=policy_fingerprint(cfg,mappings,plan.get("scope"),plan.get("source_ids")):
                await say("Policy changed; discard the old scan and start /filmrepair all."); return
            status=await say(summary(plan))
            plan=await preview_targeted(ctx,cfg,mappings,plan["scope"],plan) if plan.get("scope") in TARGETED_SCOPES else await preview(ctx,client,cfg,mappings,status,plan)
            await _edit(status,summary(plan),None); return
        if not plan or (action=="apply" and (plan["status"]!="preview" or len(args)!=2 or args[1]!=plan["token"])) or (action=="resume" and plan["status"] not in ("applying","paused")):
            await say("No matching approved preview or interrupted job. /filmrepair status"); return
        if plan["config"]!=policy_fingerprint(cfg,mappings,plan.get("scope"),plan.get("source_ids")):
            await say("Parser rules or manifest changed. Do not apply stale evidence; restore the previous policy before resuming an approved job."); return
        plan["status"]="applying"; await checkpoint(db,plan)
        ctx.filmrepair_preserve=True
        status=await say(summary(plan))
        await run_apply(ctx,client,plan,cfg,status)
        await _edit(status,summary(plan),None)
    except Exception:
        log.exception("Film repair stopped")
        await say("Film repair stopped with an error. Check logs and /filmrepair status; an approved job can resume.")
    finally:
        ctx.maintenance=None

