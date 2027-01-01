"""Turn messy Telegram filenames into structured data.

    "Adam.2019.720p.WEBRip.800MB.x264-GalaxyRG.mkv"
 -> title "Adam", year 2019, 720p, WEBRip, x264, encoder "GalaxyRG", MKV

Everything after the first "technical" token (year, resolution, source,
codec, season marker) is metadata; everything before it is the title.
The encoder/uploader is a best guess (see _pick_group) and is simply left
blank when the filename gives no clear sign of one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from normalize import normalize

VIDEO_EXTS = {"mkv", "mp4", "avi", "mov", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "3gp", "ts", "vob", "divx"}
SUB_EXTS = {"srt", "ass", "ssa", "vtt", "sub"}
_STRIP_EXTS = VIDEO_EXTS | SUB_EXTS | {"zip", "rar", "7z", "nfo", "txt", "jpg", "png", "idx"}
_EXT = re.compile(r"\.([A-Za-z0-9]{2,4})$")
_LEAD_AT = re.compile(r"^\s*@\w+\s*[-–—_.:|]*\s*")
# Spaced-letter @handles such as "@R_A_R_B_G_Aprile_1998" or "@R A R B G-Aprile"
_LEAD_AT_SPACED = re.compile(r"^\s*@(?:[A-Za-z0-9][_ ]){2,}[A-Za-z0-9]\s*[-–—_.:|]+\s*(?=\S)")
# Spaced single-letter promo tags like "A R B G-Aprile", "A R B G Aprile", or "R A R B G Aprile"
_LEAD_SPACED_LETTERS = re.compile(
    r"^\s*(?:@?(?:[A-Za-z]\s+){3,}[A-Za-z](?:\s*[-–—:|_]\s*|\s+)|@?(?:[A-Za-z]\s+){2,}[A-Za-z]\s*[-–—:|]\s*)(?=\S)"
)
_LEAD_PROMO_WORDS = re.compile(
    r"^\s*(?:join(?:\s+our)?(?:\s+channel)?|downloaded\s+from|uploaded\s+by|powered\s+by|channel)\s*[-–—:|]\s*(?=\S)",
    re.I,
)
# A site at the very start is promo only if it looks like one: a www./http prefix, or a plain
# domain followed by a SPACED dash/colon ("Site.com - Title"). Dotted title words never match.
_LEAD_SITE = re.compile(
    r"^\s*(?:(?:https?://)?www\.\S+?|[\w-]+\.(?:com|org|info|xyz|cc|site|in|ng|io|net))"
    r"(?:\s+[-–—|:]\s+|\s*:\s+)", re.I)
_LEAD_BRACKET = re.compile(r"^\s*[\[\(\{]([^\]\)\}]{0,60})[\]\)\}]\s*[-–—_.:|]*\s*")
_BRACKET_YEAR = re.compile(r"[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]")
_BRACKET_ANY = re.compile(r"[\[\(\{]([^\]\)\}]+)[\]\)\}]")
_TLDS = {"com", "net", "org", "info", "in", "cc", "io", "tv", "me", "to", "co", "ng", "xyz", "site", "club", "world"}
_DOMAIN_FULL = re.compile(r"(?:www\.)?[\w-]+\.(?:" + "|".join(sorted(_TLDS)) + r")", re.I)
_HANDLE = re.compile(r"[-–—_.\s]*@\w+")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")
_SXXEYY = re.compile(r"^(?:ss|s|t)(\d{1,2})[ ._-]*(?:e(?:p(?:isode)?)?|x)(\d{1,3})(?:-?e?(\d{1,3}))?$", re.I)
_S_S_TYPO = re.compile(r"^s0*(\d{1,2})s0*(\d{1,3})$", re.I)
_SONLY = re.compile(r"^s(\d{1,2})$", re.I)
_EONLY = re.compile(r"^(?:e0*(\d{2,4})|ep[-._]?0*(\d{1,4})|eps?[-._]?0*(\d{1,4})|e0*(\d{1,4})[-–]e0*\d{1,4})(?:v\d)?$", re.I)
_NXNN = re.compile(r"^(\d{1,2})x(\d{2,3})$", re.I)
_SEASON_WORDS = {"season", "seasons", "staffel", "saison", "temporada", "stagione", "seizoen", "sezon", "säsong", "сезон", "sæson", "kausi"}
_EP_WORDS = {"ep", "eps", "folge", "épisode", "episodio", "episódio", "capitulo", "capítulo", "puntata", "aflevering", "bölüm", "bolum", "odcinek", "avsnitt", "серия", "jakso"}
_SPECIAL_TAG = re.compile(r"^(?:ova|oad|ona)[-._]?\d{1,3}$", re.I)
_SPECIAL_BARE_WORD = re.compile(r"^(?:ova|oad|ona)$", re.I)
_SEASON_RANGE_RE = re.compile(r"(?i)(?:\bseasons?\s*\d{1,2}\s*[-–~]\s*\d{1,2}\b|(?<![A-Za-z0-9])S0*\d{1,2}\s*[-–~]\s*S0*\d{1,2}(?![A-Za-z0-9]))")
_SERIES_PACK_RE = re.compile(r"(?i)\b(?:complete\s+series|complete\s+season|season\s+pack|full\s+season|full\s+series)\b")
_TR_BOLUM_RE = re.compile(r"(?i)(?<![A-Za-z0-9])0*(\d{1,4})\.?\s*b[öo]l[üu]m(?![A-Za-z0-9])")
_LEAD_ZERO_EP_RE = re.compile(r"^\s*0(\d)\s+[-–]\s+[A-Za-z]")
_RES = re.compile(r"^(2160|1440|1080|720|576|480|360|240)p$")
_DOT = "\x03"    # stands in for the dot inside sizes like 1.4GB while we split on dots
_SIZE = re.compile(r"^\d+([.\x03]\d+)?(kb|mb|gb|tb)$", re.I)
_TLD_WORDS = re.compile(r"(?i)^([\w-]+)\s+(com|net|org|cc|xyz|info|site|club|world|in)$")
_BR = "\x00"      # bracketed year marker
_REF = "\x01"     # bracketed text placeholder

_SOURCES = {
    "webdl": "WEB-DL", "web": "WEB", "webrip": "WEBRip", "bluray": "BluRay",
    "bdrip": "BDRip", "brrip": "BRRip", "hdrip": "HDRip", "hdtv": "HDTV",
    "dvdrip": "DVDRip", "dvdscr": "DVDScr", "hdcam": "CAM", "cam": "CAM",
    "camrip": "CAM", "hdts": "TS", "predvd": "PreDVD", "remux": "Remux",
}
_SOURCE_RANK = {"CAM": 0, "TS": 1, "PreDVD": 1, "DVDScr": 2, "HDTV": 3, "HDRip": 4,
                "DVDRip": 4, "WEBRip": 5, "WEB": 5, "WEB-DL": 6, "BRRip": 6,
                "BDRip": 6, "BluRay": 7, "Remux": 8}
_CODECS = {"x264": "x264", "h264": "x264", "avc": "x264",
           "x265": "x265", "h265": "x265", "hevc": "x265", "xvid": "XviD", "divx": "XviD"}
# Words that end the title but aren't shown on their own.
_OTHER_TECH = {"aac", "ac3", "dts", "atmos", "ddp5", "dd5", "10bit", "hdr", "hdr10", "uhd", "hq",
               "proper", "repack", "untouched", "extended", "unrated", "imax", "esub", "esubs",
               "hc", "hardsub", "dubbed", "dub", "dual", "multi", "uncut", "remastered"}
# Never an encoder name.
_NOISE = {"mkv", "mp4", "avi", "sub", "subs", "subbed", "audio", "dl", "rip", "web", "hd", "fhd", "sd",
          "dv", "sdr", "8bit", "ddp", "aac2", "truehd", "flac", "opus", "eac3", "nf", "amzn", "dsnp",
          "hmax", "atvp", "hulu", "pcok", "line", "org", "original", "clean", "internal", "limited",
          "criterion", "complete", "full", "movie", "film", "by", "www", "com", "net", "cc", "tv",
          "me", "to", "in", "io", "co", "ng", "xyz", "info", "site", "club", "world", "bluray",
          "hindi", "english", "dubbed", "ms", "mb", "gb", "esub", "esubs", "cut", "directors", "aud", "auds",
          "multi", "dual", "h", "mal"}
_LANGS = {
    "english": "English", "eng": "English", "hindi": "Hindi", "hin": "Hindi",
    "hausa": "Hausa", "yoruba": "Yoruba", "igbo": "Igbo", "pidgin": "Pidgin",
    "french": "French", "fre": "French", "fra": "French", "spanish": "Spanish",
    "spa": "Spanish", "portuguese": "Portuguese", "arabic": "Arabic",
    "korean": "Korean", "kor": "Korean", "japanese": "Japanese", "jpn": "Japanese",
    "chinese": "Chinese", "mandarin": "Chinese", "tamil": "Tamil", "telugu": "Telugu",
    "malayalam": "Malayalam", "kannada": "Kannada", "bengali": "Bengali",
    "urdu": "Urdu", "punjabi": "Punjabi", "russian": "Russian", "german": "German",
    "italian": "Italian", "turkish": "Turkish", "swahili": "Swahili",
    "amharic": "Amharic", "zulu": "Zulu", "xhosa": "Xhosa", "afrikaans": "Afrikaans",
    "twi": "Twi", "akan": "Akan",
}
_TAGS = {"dual": "Dual Audio", "multi": "Multi Audio", "esub": "ESub", "esubs": "ESub", "sub": "ESub",
         "subs": "ESub", "subbed": "ESub", "hdr": "HDR", "hdr10": "HDR", "10bit": "10-bit",
         "extended": "Extended", "uncut": "Uncut", "remastered": "Remastered", "imax": "IMAX",
         "dubbed": "Dubbed", "dub": "Dubbed"}
_SMALL = {"a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "vs", "with"}
_RES_PX = {"2160p": 2160, "1440p": 1440, "1080p": 1080, "720p": 720,
           "576p": 576, "480p": 480, "360p": 360, "240p": 240}


def quality_key_of(resolution: str | None, source: str | None) -> tuple:
    """Sort key; the biggest value is the best version: (not-cam, resolution, source)."""
    return (source not in ("CAM", "TS", "PreDVD"), _RES_PX.get(resolution or "", 0),
            _SOURCE_RANK.get(source or "", 4))


@dataclass(frozen=True)
class Parsed:
    raw: str
    title: str                      # display title, "" if nothing usable
    year: int | None = None
    kind: str = "movie"             # "movie" | "series"
    season: int | None = None
    episode: int | None = None
    resolution: str | None = None
    source: str | None = None
    codec: str | None = None
    languages: tuple[str, ...] = ()
    group: str | None = None        # encoder / uploader, best guess
    tags: tuple[str, ...] = ()      # Dubbed, Dual Audio, ESub, HDR, ...
    ext: str | None = None          # MKV, MP4, SRT, ...

    @property
    def norm_title(self) -> str:
        return normalize(self.title)

    @property
    def is_cam(self) -> bool:
        return self.source in ("CAM", "TS", "PreDVD")

    @property
    def is_sub(self) -> bool:
        return (self.ext or "").lower() in SUB_EXTS

    @property
    def quality_key(self) -> tuple:
        return quality_key_of(self.resolution, self.source)


def _valid_year(tok: str) -> bool:
    return bool(_YEAR.match(tok)) and 1888 <= int(tok) <= date.today().year + 1


def _smart_case(title: str) -> str:
    """Fix ALL-CAPS and all-lowercase names; leave mixed case alone."""
    if title != title.lower() and title != title.upper():
        return title
    words = []
    for i, w in enumerate(title.split()):
        lw = w.lower()
        if i > 0 and lw in _SMALL:
            words.append(lw)
        else:
            words.append("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")))
    return " ".join(words)


_PROMO_CACHE: dict[tuple[str, ...], list[tuple[re.Pattern, re.Pattern, re.Pattern]]] = {}


def _compile_custom_promos(promos: tuple[str, ...]) -> list[tuple[re.Pattern, re.Pattern, re.Pattern]]:
    cached = _PROMO_CACHE.get(promos)
    if cached is not None:
        return cached
    out: list[tuple[re.Pattern, re.Pattern, re.Pattern]] = []
    for phrase in sorted((str(x).strip() for x in promos if str(x).strip()), key=len, reverse=True):
        words = [w for w in re.split(r"[\s._-]+", phrase) if w]
        if not words:
            continue
        tok = r"[\s._-]+".join(re.escape(w) for w in words)
        lead = re.compile(r"(?i)^\s*@?(?:[\[({]\s*)?" + tok + r"(?:\s*[\])}])?\s*(?:[-–—|:_.]+\s*|\s+)")
        trail = re.compile(r"(?i)(?:\s+|[-–—|:_.]+)\s*(?:[\[({]\s*)?" + tok + r"(?:\s*[\])}])?\s*$")
        mid = re.compile(
            r"(?i)(?:\s+|[-–—|:_.]+)\s*(?:[\[({]\s*)?" + tok +
            r"(?:\s*[\])}])?\s*(?:[-–—|:_.]+\s*)?(?=(?:\(?(?:19|20)\d{2}\)?\b|(?:2160|1440|1080|720|576|480)p\b|x26[45]\b|hevc\b|avc\b|web[-.]?(?:dl|rip)\b|bluray\b|bdrip\b|brrip\b))"
        )
        out.append((lead, trail, mid))
    if len(_PROMO_CACHE) > 32:
        _PROMO_CACHE.clear()
    _PROMO_CACHE[promos] = out
    return out


def strip_custom_promos(value: str, promos=()) -> str:
    """Strip admin-configured promo tokens (e.g. 'PFM') as complete delimited phrases."""
    text = (value or "").strip()
    key = tuple(str(x).strip() for x in (promos or ()) if str(x).strip())
    if not text or not key:
        return text
    m = _EXT.search(text)
    ext = ""
    if m and m.group(1).lower() in _STRIP_EXTS:
        ext, text = text[m.start():], text[:m.start()]
    for lead, trail, mid in _compile_custom_promos(key):
        before = None
        while text != before:
            before = text
            text = lead.sub("", text)
            text = trail.sub("", text)
            text = mid.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip() + ext


# Observed uploader handles, matched only with an explicit @ and delimiter.
# Never strip a bare title word or an unregistered underscore handle.
_AUDITED_HANDLE = re.compile(r"(?i)^[\s_|]*@(?:I[ ._-]+M[ ._-]+D[ ._-]+B|MJ[ ._-]+Linkz|Mallu[ ._-]+Movies|Tamilrockers[ ._-]+vpn|Cinema[ ._-]+Company|C[ ._-]+V|CC[ ._-]+(?:New|Links)|FBM[ ._-]+(?:New|x265)|CK[ ._-]+Moviez|Team[ ._-]+HDT|Movie[ ._-]+Bazar[ ._-]+369|Irfan[ ._-]+Ali[ ._-]+786(?:[ ._-]+Filmy4Cab[ ._-]+com)?|Gx[ ._-]+Movies|OMKV[ ._-]+Movies|MC[ ._-]+4U|Adult[ ._-]+MovieX|BM[ ._-]+Links|Cinema[ ._-]+Beacon|FBM[ ._-]+(?:Tamil|Telugu|Malayalam|Kannada|Hindi)|CC[ ._-]+X265|Tamilrockers[ ._-]+TG|Mc[ ._-]+South|Tamil[ ._-]+Moviesu|R[ ._-]+A[ ._-]+R[ ._-]+B[ ._-]+G|RARBG|HEVC_Moviesz|CU_ALL|mobile_mm|MM_New|MM_Links|MM_Linkz|MM_Old|x265_E4E|E4E_Rockers|CC_All|TROLLDCOMPANY|Tamil_LinkzZ|telugu_moviez|ASIAN_KING|PkOne|mkv[ _.-]+blasters|mfmixsouth|mfmixdub|mfmixgujarati|mxg00|MCArchives|Flickpix|moviegallery|WMR|CC|CK|IM)(?=[ ._\-:|])[\s._\-:|]+")

# Confirmed historical uploader labels, anchored at the beginning only.
_AUDITED_LABEL = re.compile(r"(?i)^[\s_]*(?:BM[ ._-]+Links|Cinema[ ._-]+Beacon|Tamilrockers[ ._-]+TG|Mc[ ._-]+South|Tamil[ ._-]+Moviesu|R[ ._-]+A[ ._-]+R[ ._-]+B[ ._-]+G|E4E[ ._-]+Rockers|E4E|αнмα∂[ ._-]+ғαιвεяs|MM[ ._-]+(?:New|Links|Linkz|Old)|Tamil[ ._-]+LinkzZ|telugu[ ._-]+moviez|TROLLDCOMPANY|CK[ ._-]+(?:Moviez|™)|CC[ ._-]+ALL[ ._-]+MOVIES2|CC[ ._-]+ALL|HEVC[ ._-]+Moviesz|mfmixdub|mfmixsouth)(?=[ ._\-:|])[\s._\-:|]+")

# A language by itself is only a prefix when explicitly tagged with @ and
# followed by a filename with release evidence; bare titles such as Tamil Padam
# or Hindi Medium must never be changed.
_AUDITED_HEADER = re.compile(
    r"(?i)^\s*(?:Channel\s+(?=@I[ ._-]+M[ ._-]+D[ ._-]+B)|"
    r"Telegram\s+@chuksmediaofficial\s+for\s+more[\s._-]+|"
    r"Tg\s+@(?:StreamersHub|MoviesHuntHD)[\s._-]+|"
    r"\[(?:HK|US)\]\s*Join\s+@(?:ғanѕzz|fanszz)[\s._-]+)"
)
_LANGUAGE_HANDLE = re.compile(r"(?i)^\s*@(Tamil|Telugu|Malayalam|Kannada|Hindi)(?=[ ._\-:|])[ ._\-:|]+")
_RELEASE_CUE = re.compile(r"(?i)(?<![A-Za-z0-9])(?:19\d{2}|20\d{2}|\d{3,4}p|4k|x26[45]|h26[45]|hevc|bluray|hdrip|dvdrip|web[ ._-]?(?:dl|rip)|s\d{1,2}e\d{1,3})(?![A-Za-z0-9])")
# Verified by the read-only December prefix followup. These are anchored
# uploader forms only: do not generalize to bare Movie or language words.
_FOLLOWUP_PREFIX = re.compile(r"(?i)^\s*(?:@Cine[._ -]+Beacon[ ._-]+|@?Film_Corner_Tg[ ._-]+|@MOHLK_MG[\s_]*\|[\s_]*)")
# Distinctive source delimiters observed in the Hurt Locker audit. GC is
# short, so require a dated release AND technical evidence; never strip GC
# followed by an ordinary space. Infotainment_ has dated extension-only files.
_DATED_PREFIX_YEAR = re.compile(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?![A-Za-z0-9])")
_PREFIX_TECH = re.compile(r"(?i)(?<![A-Za-z0-9])(?:\d{3,4}p|4k|x26[45]|h26[45]|hevc|bluray|hdrip|dvdrip|web[ ._-]?(?:dl|rip)|brrip|bdrip)(?![A-Za-z0-9])")
_GC_PROMO = re.compile(r"(?i)^\s*GC[_.]+")
_INFOTAINMENT_PROMO = re.compile(r"(?i)^\s*Infotainment_+")
_FILM_POK_PROMO = re.compile(r"(?i)^\s*(?:\[HM\][._ ]+)?Film_pok[.]+")
_PIPE_PROMO = re.compile(r"^\s*\|[ \t_.]+")
def reviewed_bare_prefix(name):
    for pattern in (_GC_PROMO, _INFOTAINMENT_PROMO, _FILM_POK_PROMO, _PIPE_PROMO):
        m = pattern.match(name or "")
        if not m:
            continue
        rest = name[m.end():]
        if not _DATED_PREFIX_YEAR.search(rest):
            continue
        tech = _PREFIX_TECH.search(rest)
        ext = rest.rsplit(".", 1)[-1].casefold() if "." in rest else ""
        edition = pattern is _GC_PROMO and ext in VIDEO_EXTS and re.search(
            r"(?i)(?:19|20)\d{2}[ ._]+EXTENDED\.[A-Za-z0-9]+$", rest)
        if tech or edition or (pattern is _INFOTAINMENT_PROMO and ext in VIDEO_EXTS):
            return m
    return None

# Widely separated live samples corroborated these exact encoded domain
# labels. They use literal dots or underscores, not a space-delimited guess.
_REVIEWED_DOMAIN = re.compile(
    r"(?i)^\s*www[._](?:1tamilmv[._](?:art|bar|cc|cloud|email|fans|fun|golf|guru|live|mx|nl|one|org|pro|pw|sbs|space|team|us|vin|work)"
    r"|2movierulz[._](?:gs)"
    r"|4movierulz[._](?:ag)"
    r"|6movierulz[._](?:com)"
    r"|7movierulz[._](?:cc|sh)"
    r"|cpasbien[._](?:com)"
    r"|dvdwap[._](?:com)"
    r"|dvdwo[._](?:pw|site)"
    r"|htpmovies[._](?:org)"
    r"|malayalamdubbed[._](?:ml)"
    r"|movcr[._](?:st|to)"
    r"|moviezcorner[._](?:ga)"
    r"|tamilblasters[._](?:bid|bz|eu|me|one|party|pl|re|top|uk|wf|ws)"
    r"|tamilmv[._](?:bid|city|io|mx)"
    r"|tamilrockers[._](?:at|by|com|lv|to|ws)"
    r"|x265lk[._](?:com))"
    r"(?=[\s._:|+-])[\s._:|+-]+"
)
_REVIEWED_JOINED_LABEL = re.compile(r"(?i)^\s*(?:NewRelease(?:[._]+|\s+[-–—:|]\s+)|DVDWO_+|DVDWORLD_+|MoviesClub_+|Movie_Fanatics_+|Vaker_Media_+|Troll_movies_+|Cinema_kottaka[\s._]+|Moviez_India[._]+|Emp_official_+)")
_REVIEWED_SHORT_LABEL = re.compile(r"(?i)^\s*(?:CVM[.]+[ \t]*|MM[._]+|CG_+|DSG[.]+|FL_+|MF_+(?!(?:mixsouth|mixdub)(?:[\s._-]|$))|CB_+(?!link[sz](?:[\s._-]|$))|MC[._]+(?!(?:4u|south|media|archives|linkzz|bollywood)(?:[\s._-]|$))|MW_+(?!link[sz](?:[\s._-]|$))|WML[._]+)")
_REVIEWED_AT_UNDERSCORE = re.compile(r"(?i)^[\s_|]*@(?:CVM|Jesseverse|OB|GC|Kande76)_+")
_REVIEWED_KDG = re.compile(r"(?i)^\s*KDG_+")
# Multi-film independent evidence from the targeted follow-up to the jump audit.
_TARGETED_TAGGED_PROMO = re.compile(
    r"(?i)^[\s_|]*@(?:troll_movies|cinema_kottaka|moviez_india|kdash_movies|and_flix|cinimaa_in|tr_malayalam|emp_official|le_mas|tmw_ch)"
    r"(?=[\s._:|+-])[\s._:|+-]+"
)
# Exact uploader forms confirmed against dated, independently indexed video
# destinations in the 27 December leading-promo audit. Never strip plain
# "Movies", a bare language, a partial handle, or an undated release.
_REVIEWED_MOVIES_TAG = re.compile(
    r"(?i)^[\s_|]*@(?:zee5_movies_official|hd_movies_club|hezz_movies_cafe|movies_now2|movies_hutt|"
    r"(?:ee|star|yt|ch|hezz|mall|hevc|kfi|saina|anylink|malayalam|jeevan|m4|keerthy|msd|tamildub)[ ._-]+movies)"
    r"(?=[\s._:|+-])[\s._:|+-]+"
)
_REVIEWED_MOVIES_KATTA = re.compile(r"(?i)^\s*movies_katta_official[.]+[ \t]*")
# 28 December: independently corroborated source labels. Match the
# observed delimiters only, not bare abbreviations or general title words.
_DEC28_PROMO = re.compile(
    r"(?i)^\s*(?:F&T_+[ \t]*|CT™️?_+[ \t]*|Cinema_Company[\s_]+|"
    r"DVDWO(?:RLD)?[ \t]+(?:[-–—][ \t]+)?|RWD\.+[ \t]*|HCF_+[ \t]*|"
    r"@(?:CW|AM)_+[ \t]*|@CB_NETFLIX\.+[ \t]*|@mal_mm\.+[ \t]*|"
    r"@MS_4U[ \t]+|M\.HJ\.+[ \t]*)"
)
# Second targeted sweep: each tag below has matching dated videos in at
# least two distinct destination identities. Bare words require the observed
# delimiter; general "Cinema", "Movies", "Rated X" and "AM" stay untouched.
_DEC28_EXTRA = re.compile(
    r"(?i)^[ \t_]*(?:Cinema[ _]world_+[ \t]*|Cinemaa_Company[\s_]+|"
    r"WorldCinemaToday(?:_+|[ \t]+)|(?-i:ALL Movies)[ \t]+|(?-i:ALL_Movies)_+[ \t]*|"
    r"(?-i:AMH|MAPTAP)[ \t]+|Ccineclub[-_]+[ \t]*|DVDWOPW(?:[._]+|[ \t]+(?:-[ \t]+)?)|"
    r"MASHOBUC_+[ \t]*|MoviesHub_+[ \t]*|@MOLLYWO_+[ \t]*|"
    r"@erotic_mm\.+[ \t]*|@?PM_All[ \t]+|@Rated_X[ \t]+|@?uteam_+[ \t]*|"
    r"@colorkannadi_moviezz[ \t]+|@Mammookka_Media[ \t]+-[ \t]+|"
    r"@Mc_Moviez[ .]+|@mollywood_1[ \t]+|@Movie_Blasters1[ \t]+|Cinema_villa[ \t]+)"
)
# AM is also a legitimate title word (e.g. Am I OK?). Only the three
# explicitly reviewed bare AM_ title/year pairs qualify; tagged @AM_ is distinct.
_DEC28_BARE_AM = re.compile(
    r"(?i)^\s*AM_+[ \t]*(?=(?:3[ ._]+Moonu[ ._\[(]+2012|"
    r"Chak[ ._]+de[ ._]+india[ ._\[(]+2007|Eternals[ ._\[(]+2021)(?!\d))"
)
# January 1: source filenames corroborate these exact release labels across
# separate films. The shorter OB spelling requires a dotted/underscore form
# plus dated technical evidence. Never strip plain OB or a bare title word.
_JAN01_DATED_TECH_PROMO = re.compile(r"(?i)^\s*(?:TIF_HW_+|HN_+|OB[._]+|@FBM_Dubbed[ ._-]+|@SwM_Links_+)")
_JAN01_SM4_PROMO = re.compile(r"(?i)^\s*SM4_+")

_PREFIX_KMOVIE = re.compile(r"(?i)(?<![A-Za-z0-9])Kmovie(?![A-Za-z0-9])")
_PREFIX_NO_TITLE = re.compile(r"(?i)^(?:(?:19|20)\d{2}|\d{3,4}p|x26[45]|hevc)(?![A-Za-z0-9])")

def reviewed_jump_prefix(name):
    for pattern in (_REVIEWED_DOMAIN,_REVIEWED_JOINED_LABEL,_REVIEWED_SHORT_LABEL,_REVIEWED_AT_UNDERSCORE,_REVIEWED_KDG,_TARGETED_TAGGED_PROMO,_REVIEWED_MOVIES_TAG,_REVIEWED_MOVIES_KATTA,_DEC28_PROMO,_DEC28_EXTRA,_DEC28_BARE_AM,_JAN01_DATED_TECH_PROMO,_JAN01_SM4_PROMO):
        m=pattern.match(name or "")
        if not m:continue
        rest=name[m.end():]
        # One reviewed numeric-title exception, not a generic second-year guess.
        numeric_title=(pattern is _DEC28_PROMO and re.match(r"(?i)^\s*DVDWORLD[ \t]+$",m.group())
                       and re.match(r"^1983[\s._]+2014(?!\d)",rest))
        if not (_DATED_PREFIX_YEAR.search(rest) or _GLUED_TECH_YEAR.search(rest) or _GLUED_RELEASE_YEAR.search(rest)) or (_PREFIX_NO_TITLE.match(rest) and not numeric_title):continue
        tech=_PREFIX_TECH.search(rest)
        ext=rest.rsplit(".",1)[-1].casefold() if "." in rest else ""
        if pattern in (_REVIEWED_SHORT_LABEL,_JAN01_DATED_TECH_PROMO) and not tech:continue
        if pattern is _REVIEWED_KDG and not _PREFIX_KMOVIE.search(rest):continue
        if tech or ext in VIDEO_EXTS|SUB_EXTS:return m
    return None

# A verified series-specific source can carry one-digit episode markers that
# are otherwise ambiguous in movie filenames. Only normalize those markers
# after this explicit header, not generic E4 tokens or trailing title numbers.
_REVIEWED_SERIES_HEADER = re.compile(r"(?i)^\s*@(?:filmserial_korean\s*[-:|]\s*|F_KHJ[. _-]+)")
_M_HJ_SERIES_HEADER = re.compile(r"(?i)^\s*M\.HJ\.+")
_KNOWN_EP = re.compile(r"(?i)(?<![A-Za-z0-9])E\d{1,4}(?![A-Za-z0-9])")
_SINGLE_KNOWN_EP = re.compile(r"(?i)(?<![A-Za-z0-9])E([1-9])(?![A-Za-z0-9])")

# Observed Dragon Ball episode release families, not numbered theatrical movies.
_DB_SUPER_HEAD = re.compile(r"(?i)^\s*αηιмє[ _]+¢нαηηєℓ[ ._-]+(\d{1,3})[ ._-]+dragon[ ._-]*ball[ ._-]+super(?=[ ._-])")
_DB_SUPER_EP = re.compile(r"(?i)^\s*(?:\[HorribleSubs\][ ._-]+)?dragon[ ._-]*ball[ ._-]+super[ ._-]+(?:(?:episode|episod)[ ._-]+)?(\d{1,3})(?=[ ._\[(\-]|$)")
_DB_HEROES_EP = re.compile(r"(?i)^\s*dragon[ ._-]*ball[ ._-]+heroes[ ._-]+(\d{1,3})(?=[ ._\[(\-]|$)")
_DB_Z_EP = re.compile(r"(?i)^\s*dragon[ ._-]*ball[ ._-]+z[ ._-]+episode[ ._-]+(\d{1,3})(?=[ ._\[(\-]|$)")

def dragon_episode_name(raw):
    for name,pattern,limit in (("Dragon Ball Super",_DB_SUPER_HEAD,131),
                               ("Dragon Ball Super",_DB_SUPER_EP,131),
                               ("Dragon Ball Heroes",_DB_HEROES_EP,999),
                               ("Dragon Ball Z",_DB_Z_EP,291)):
        m=pattern.match(raw or "")
        if m and 1<=int(m[1])<=limit:
            rest=raw[m.end():]
            # Only observed episode tails, not a numbered movie subtitle or year.
            if pattern is _DB_SUPER_HEAD and not re.fullmatch(r"(?i)[ ._-]*(?:(?:mp4|mkv)[ ._-]*)?(?:eng(?:[ ._-]+sub)?[ ._-]*)?\.(?:mp4|mkv|avi)",rest):
                continue
            if pattern in (_DB_SUPER_EP,_DB_HEROES_EP) and not re.match(r"(?i)^[ ._-]*(?:\.(?:mp4|mkv)$|(?:mp4|mkv)$|\[\d{3,4}p\]|\(\d{3,4}p\))",rest):
                continue
            ext=raw.rsplit(".",1)[-1].casefold()
            if ext in VIDEO_EXTS|SUB_EXTS:
                if pattern is _DB_Z_EP:
                    tail=re.match(r"(?i)^[ ._-]+and[ ._-]+(\d{1,3})(?=[ ._-])",rest)
                    if tail and int(m[1])<=int(tail[1])<=limit:
                        return f"{name} E{int(m[1]):03d}-E{int(tail[1]):03d}"+rest[tail.end():]
                return f"{name} E{int(m[1]):03d}"+rest
    return None

def reviewed_series_filename(raw):
    dragon=dragon_episode_name(raw)
    if dragon:return dragon
    m=_REVIEWED_SERIES_HEADER.match(raw or "")
    mhj = _M_HJ_SERIES_HEADER.match(raw or "") if not m else None
    m=m or mhj
    if not m:return None
    rest=raw[m.end():]
    if not _KNOWN_EP.search(rest):return None
    if mhj:
        # Some observed files use E13-14 or E10-480p; retain the exact
        # numbers while separating explicit episode and quality markers.
        rest=re.sub(r"(?i)\b(E\d{1,4})-(\d{1,4})(?![\w])",r"\1-E\2",rest)
        rest=re.sub(r"(?i)\b(E\d{1,4})-(?=\d{3,4}p\b)",r"\1 ",rest)
    return _SINGLE_KNOWN_EP.sub(r"E0\1",rest)

# Verified numbered Intermedia release collection: explicit rank, title and
# year must agree with an existing catalogue identity. Never strip arbitrary
# numeric titles (12 Angry Men, 1917, 2001, etc.).
_INTERMEDIA_HEAD = re.compile(r"^([1-9]\d{0,2})\.")
_INTERMEDIA_TAIL = re.compile(r"(?i),\[Intermedia™\]\.(?:mkv|mp4|avi)$")
_INTERMEDIA_KEYS = frozenset({
    (1, 'the shawshank redemption', 1994),
    (2, 'the godfather', 1972),
    (3, 'the godfather part 2', 1974),
    (4, 'the dark knight', 2008),
    (5, '12 angry men', 1957),
    (6, 'schindlers list', 1993),
    (7, 'pulp fiction', 1994),
    (10, 'fight club 10th anniversary edition', 1999),
    (11, 'the lord of the rings the fellowship of the ring', 2001),
    (12, 'star wars episode v the empire strikes back', 1980),
    (13, 'forrest gump', 1994),
    (14, 'inception', 2010),
    (17, 'the matrix', 1999),
    (18, 'goodfellas', 1990),
    (19, 'star wars episode iv a new hope', 1977),
    (20, 'seven samurai', 1954),
    (21, 'city of god', 2002),
    (22, 'se7en', 1995),
    (23, 'the silence of the lambs', 1991),
    (24, 'the usual suspects', 1995),
    (25, 'its a wonderful life', 1946),
    (26, 'life is beautiful', 1997),
    (27, 'leon the professional', 1994),
    (28, 'once upon a time in the west', 1968),
    (30, 'interstellar', 2014),
    (31, 'spirited away', 2001),
    (32, 'saving private ryan', 1998),
    (33, 'american history x', 1998),
    (35, 'city lights charles chaplin', 1931),
    (36, 'psycho', 1960),
    (37, 'indiana jones and the raiders of the lost ark', 1981),
    (38, 'rear window', 1954),
    (40, 'charlie chaplin modern times', 1936),
    (41, 'the green mile', 1999),
    (44, 'whiplash', 2014),
    (45, 'the departed', 2006),
    (46, 'back to the future', 1985),
    (47, 'memento', 2000),
    (48, 'gladiator extended remastered', 2000),
    (49, 'apocalypse now', 1979),
    (50, 'dr strangelove', 1964),
    (52, 'the prestige', 2006),
    (53, 'alien', 1979),
    (54, 'the lion king 1 1 2', 2004),
    (55, 'the great dictator', 1940),
    (56, 'the lives of others', 2006),
    (57, 'cinema paradiso', 1988),
    (58, 'the shining', 1980),
    (59, 'paths of glory', 1957),
    (60, 'django unchained', 2012),
    (61, 'the dark knight rises', 2012),
    (62, 'wall e', 2008),
    (63, 'american beauty', 1999),
    (65, 'aliens 2', 1986),
    (66, 'citizen kane', 1941),
    (67, 'north by northwest', 1959),
    (68, 'princess mononoke', 1997),
    (69, 'oldboy', 2003),
    (70, 'vertigo', 1958),
    (71, 'das boot', 1981),
    (72, 'star wars episode vi return of the jedi', 1983),
    (73, 'once upon a time in america', 1984),
    (74, 'm', 1931),
    (75, 'amelie', 2001),
    (77, 'reservoir dogs', 1992),
    (78, 'braveheart', 1995),
    (79, 'toy story 3', 2010),
    (80, 'a clockwork orange', 1971),
    (81, 'requiem for a dream', 2000),
    (82, 'taxi driver', 1976),
    (83, 'double indemnity', 1944),
    (84, 'to kill a mockingbird', 1962),
    (85, 'lawrence of arabia', 1962),
    (86, 'eternal sunshine of the spotless mind', 2004),
    (87, 'full metal jacket', 1987),
    (88, 'amadeus', 1984),
    (89, 'the sting', 1973),
    (91, 'bicycle thieves', 1948),
    (92, 'inside out', 2015),
    (93, '2001 a space odyssey', 1968),
    (94, 'snatch', 2000),
    (95, 'monty python and the holy grail', 1975),
    (97, 'toy story', 1995),
    (98, 'l a confidential', 1997),
    (99, 'for a few dollars more', 1965),
    (100, 'rashoman', 1950),
    (101, 'inglourious basterds', 2009),
    (102, 'the apartment', 1960),
    (104, 'indiana jones and the last crusade', 1989),
    (105, 'a separation', 2011),
    (106, 'metropolis', 1927),
    (108, 'scarface', 1983),
    (110, 'batman begins', 2005),
    (111, 'some like it hot', 1959),
    (113, 'unforgiven', 1992),
    (114, '3 idiots', 2009),
    (115, 'up', 2009),
    (116, 'the hunt', 2012),
    (117, 'raging bull', 1980),
    (118, 'downfall', 2004),
    (119, 'good will hunting', 1997),
    (120, 'die hard', 1988),
    (121, 'the great escape', 1963),
    (122, 'chinatown', 1974),
    (123, 'heat', 1995),
    (124, 'on the waterfront', 1954),
    (125, 'sunrise a song of two humans', 1927),
    (126, 'pans labyrinth', 2006),
    (128, 'my neighbor totoro', 1988),
    (129, 'the bridge on the river kwai', 1957),
    (131, 'ikiru', 1952),
    (132, 'ran', 1985),
    (134, 'blade runner final cut', 1997),
    (135, 'the secret in their eyes', 2009),
    (136, 'lock stock and two smoking barrels', 1998),
    (137, 'wild strawberries', 1957),
    (138, 'the general', 1926),
    (139, 'sholay', 1975),
    (140, 'the elephant man', 1980),
    (141, 'casino', 1995),
    (142, 'howls moving castle', 2004),
    (143, 'warrior', 2011),
    (145, 'v for vendetta', 2005),
    (146, 'gran torino', 2008),
    (147, 'judgment at nuremberg', 1961),
    (148, 'a beautiful mind', 2001),
    (149, 'the big lebowski', 1998),
    (150, 'rebecca', 1940),
    (151, 'the deer hunter', 1978),
    (152, 'how to train your dragon', 2010),
    (153, 'gone with the wind', 1939),
    (155, 'mad max fury road', 2015),
    (157, 'trainspotting', 1996),
    (158, 'incendies', 2010),
    (159, 'dial m for murder', 1954),
    (160, 'the sixth sense', 1999),
    (161, 'into the wild', 2007),
    (162, 'it happened one night', 1934),
    (163, 'finding nemo', 2003),
    (164, 'gone girl', 2014),
    (165, 'no country for old men', 2007),
    (166, 'the thing', 1982),
    (167, 'mary and max', 2009),
    (168, 'rush', 2013),
    (169, 'the maltese falcon', 1941),
    (170, 'kill bill vol 1', 2003),
    (171, 'life of brian', 1979),
    (172, 'the wages of fear', 1953),
    (173, 'hotel rawanda', 2008),
    (174, 'platoon', 1986),
    (176, 'butch cassidy and the sundance kid', 1969),
    (178, 'the 400 blows', 1959),
    (179, 'stand by me', 1986),
    (182, '12 years a slave', 2013),
    (183, 'the princess bride', 1987),
    (185, 'the grand budapest hotel', 2014),
    (186, 'amores perros', 2000),
    (188, 'million dollar baby', 2004),
    (189, 'annie hall', 1977),
    (190, 'shutter island', 2010),
    (191, 'ben hur', 1959),
    (192, 'the grapes of wrath', 1940),
    (193, 'wild tales', 2014),
    (194, 'hachiko a dogs story', 2009),
    (195, 'nausicaa of the valley of the wind', 1984),
    (196, 'les diaboliques', 1955),
    (197, 'stalker', 1979),
    (198, 'ghandi', 1982),
    (200, 'eight and a half', 1963),
    (250, 'spotlight', 2015),
})

def reviewed_intermedia_prefix(name):
    head=_INTERMEDIA_HEAD.match(name or "")
    if not head or not _INTERMEDIA_TAIL.search(name):return None
    rest=name[head.end():]
    for y in re.finditer(r"(?<!\d)(?:19|20)\d{2}(?!\d)",rest):
        if (int(head.group(1)),normalize(rest[:y.start()]),int(y.group())) in _INTERMEDIA_KEYS:return head
    return None

# Observed recurring uploader labels; bare HW/PM remain valid title words.
_PROMINENT_PROMO = re.compile(r"(?i)^\[TIF\]\.HW\.|^MLM_")
_PM_HEVC_PREFIX = re.compile(r"(?i)^PM_")
_PM_HEVC_TAG = re.compile(r"(?i)@PM_HEVC(?=[\s._\-\])}]|$)")

def reviewed_prominent_prefix(name):
    name = name or ""
    m = _PROMINENT_PROMO.match(name)
    if not m and _PM_HEVC_TAG.search(name):
        m = _PM_HEVC_PREFIX.match(name)
    return m if m and _RELEASE_CUE.search(name[m.end():]) else None

def reviewed_followup_prefix(name):
    prominent=reviewed_prominent_prefix(name)
    if prominent:return prominent
    numbered=reviewed_intermedia_prefix(name)
    if numbered:return numbered
    m=_FOLLOWUP_PREFIX.match(name or "")
    if m and _RELEASE_CUE.search(name[m.end():]):
        return m
    # Only the specific reviewed Film_pok caption form is eligible here.
    if _FILM_POK_PROMO.match(name or ""):
        return reviewed_bare_prefix(name)
    return None

_RARBG_SUFFIX = re.compile(r"(?i)(?<![A-Za-z0-9])R[ ._-]+A[ ._-]+R[ ._-]+B[ ._-]+G(?=\s*[\])}]?\s*$)")
_GLUED_TECH_YEAR = re.compile(r"(?i)(?<!\d)((?:19|20)\d{2})(?=(?:(?:2160|1440|1080|720|576|480|360)p|BDRip|BRRip|BluRay|WEBRip|WEB[ ._-]?DL|HDRip|Extended|Remastered|Unrated)(?![A-Za-z0-9]))")
_GLUED_RELEASE_YEAR = re.compile(r"(?i)(?<![A-Za-z0-9])((?:19|20)\d{2})(Tamil|Telugu|Malayalam|Kannada|Hindi)(?=[ ._-]+(?:\d{3,4}p|x26[45]|h26[45]|hevc|hdrip|dvdrip|bluray|web[ ._-]?(?:dl|rip))(?![A-Za-z0-9]))")

# Confirmed explicitly tagged source labels from the 26 December live filename
# sample. No bare words, unknown handles, or tags lacking a release cue are
# added to the stripping policy. Match the composite CC handle before @CC.
_OBSERVED_RELEASE_HANDLE = re.compile(
    r"(?i)^[\s_|]*@(?:MoviezzClub|ML|TM[ ._-]+LMO|Cinematic[ ._-]+world|"
    r"Mc[ ._-]+Media|Horror[ ._-]+Box|Rarefilms|PM[ ._-]+Linkz|"
    r"CC[ ._-]+TamilDubbed|DVDD[ ._-]+WORLD|Moviez[ ._-]+Time|"
    r"SF[ ._-]+Links|cinemaathattakam[ ._-]+chanel|a2z[ ._-]+moviez|"
    r"Movies[ ._-]+Trigger|Mallu[ ._-]+Rockers|bb[ ._-]+movie|"
    r"Sinhala[ ._-]+Movies|CinemaBucket|PM[ ._-]+Mallu|ACF[ ._-]+movies)"
    r"(?=[\s._\-:|])[\s._\-:|]+"
)

# Exact tagged handles corroborated by at least two distinct dated film identities
# in the 26 Dec live audit. Require the observed explicit separator (not an
# underscore alone) and a release cue; never strip these as bare title words.
_RECOVERY_PROMO_HANDLE = re.compile(
    r"(?i)^[\s_|]*@(?:"
    r"mw_linkz|mv_pd|cb_linkz|hezz_movies|cb_links|"
    r"pm_old|movie_collectionx|cinema_villa|c4_villa|mmmoviemaniac_|"
    r"cinema_petty|mc_bollywood|mc_linkzz|telugupalaka_ht|yt_movies|"
    r"gd_cs|f_khj|movie_fanatics|tamilmv_live|cinemagramz_new|"
    r"country_fellows|el_chats|fp_mg|mm_all|mt_new|"
    r"pf_hw|pm_tamil|swm_links|uhd_moviess)"
    r"(?=[\s.\-:|])[\s._\-:|]+"
)

# Independently observed across separate dated productions in the January
# scatter audit. Compound HEVC tags must be consumed before the shorter
# @CK/@MM handles, otherwise HEVC is mistaken for the title.
_JAN01_COMPOUND_PROMO = re.compile(
    r"(?i)^\s*(?:@(?:MJ[._]HEVC|FC_HEVC|CK[._]HEVC|MM[ _]HEVC|Mc_Paradiso|Clipmate_Movie|hindi_movie|ytsmovies)"
    r"(?=[ ._:\-])(?:[ ._:\-]+)|Mzone(?:_+|\][ ._]+)|ECT[ \t]+-[ \t]+|"
    r"🎥Cinematic[ _]World🖤[ \t]*|@filmeh[ \t]+کانال فیلمه[ \t]+)"
)

def reviewed_compound_prefix(name):
    m = _JAN01_COMPOUND_PROMO.match(name or "")
    if not m:
        return None
    rest=name[m.end():]
    ext=rest.rsplit(".",1)[-1].casefold() if "." in rest else ""
    if ext not in VIDEO_EXTS|SUB_EXTS or not _DATED_PREFIX_YEAR.search(rest) or _PREFIX_NO_TITLE.match(rest):
        return None
    return m

def strip_audited_prefix(name: str) -> str:
    for _ in range(4):
        prominent = reviewed_prominent_prefix(name)
        headed = _AUDITED_HEADER.sub("", name[prominent.end():] if prominent else name)
        compound = reviewed_compound_prefix(headed)
        if compound:
            headed = headed[compound.end():]
        bare = reviewed_bare_prefix(headed)
        if bare:
            headed = headed[bare.end():]
        verified = _RECOVERY_PROMO_HANDLE.match(headed)
        if verified and _RELEASE_CUE.search(headed[verified.end():]):
            headed = headed[verified.end():]
        observed = _OBSERVED_RELEASE_HANDLE.match(headed)
        if observed and _RELEASE_CUE.search(headed[observed.end():]):
            headed = headed[observed.end():]
        cleaned = _AUDITED_LABEL.sub("", _AUDITED_HANDLE.sub("", headed))
        # Longer pre-existing source labels always take precedence over short acronyms.
        jumped = reviewed_jump_prefix(cleaned)
        if jumped:
            cleaned = cleaned[jumped.end():]
        followup = reviewed_followup_prefix(cleaned)
        if followup:
            cleaned = cleaned[followup.end():]
        m = _LANGUAGE_HANDLE.match(cleaned)
        if m and _RELEASE_CUE.search(cleaned[m.end():]):
            cleaned = cleaned[m.end():]
        if cleaned == name:
            break
        name = cleaned
    return name

def _strip_promo(name: str, promos=()) -> str:
    name = strip_audited_prefix(name)
    if promos:
        name = strip_custom_promos(name, promos)
    for _ in range(4):
        before = name
        bare = name.strip()
        if bare.startswith("@") and "_" in bare:
            # An underscore is a filename separator, not proof of a promo.
            # Preserve the prefix unless the admin registered it through /addpromo.
            pass
        else:
            m_sp = _LEAD_AT_SPACED.match(name)
            if m_sp:
                name = name[m_sp.end():]
            else:
                name = _LEAD_AT.sub("", name)
        name = _LEAD_SPACED_LETTERS.sub("", name)
        name = _LEAD_PROMO_WORDS.sub("", name)
        name = _LEAD_SITE.sub("", name)
        m = _LEAD_BRACKET.match(name)
        if m and not re.search(r"(?:19|20)\d{2}", m.group(1)):
            b_toks = re.sub(r"[._+~-]", " ", m.group(1)).split()
            if _series_tag(b_toks) is None and not any(
                _SPECIAL_TAG.match(x.lower()) or _SPECIAL_BARE_WORD.match(x.lower()) for x in b_toks
            ):
                name = name[m.end():]
        if name == before:
            break
    return name


def _known(low: str) -> bool:
    flat = low.replace("-", "")
    return bool(_RES.match(low) or low in ("4k", "uhd") or flat in _SOURCES or flat in _CODECS
                or flat in _OTHER_TECH or flat in _NOISE or flat in _LANGS or low.isdigit()
                or _SIZE.match(low) or _YEAR.match(low))


def _valid_group(g: str) -> bool:
    g = g.strip()
    return 2 <= len(g) <= 30 and bool(re.search(r"[A-Za-z]", g)) and g.lower() not in _NOISE \
        and not _known(g.lower())


def _clean_group(txt: str) -> str:
    txt = " ".join(txt.split())
    m = _TLD_WORDS.match(txt)
    return f"{m.group(1)}.{m.group(2).lower()}" if m else txt


def _series_tag(toks: list[str], lead_nxnn: bool = True):
    """First season/episode tag anywhere in the tokens: (index, season, episode, tokens used) or None.
    Looks like S01E01, S1E1, S01, E01, Ep-01, S03X02, S01S01, SS03E01, 1x01, "Season 2",
    localized Season/Episode markers, Turkish "32 Bölüm", or anime [OVA].
    'S1m0ne', 'Se7en', and a standalone '10x10' stay films."""
    for i, tok in enumerate(toks):
        if tok.startswith((_BR, _REF)):
            continue
        low = tok.lower().strip("-")
        m = _SXXEYY.match(low) or _S_S_TYPO.match(low)
        if m:
            return i, int(m.group(1)), int(m.group(2)), 1
        m = _SONLY.match(low)
        if m:
            return i, int(m.group(1)), None, 1
        m = _EONLY.match(low)
        if m:
            ep_str = next((g for g in m.groups() if g is not None), "0")
            return i, None, int(ep_str), 1
        m = _NXNN.match(low)
        if m and (i > 0 or (lead_nxnn and not any(_valid_year(t.lstrip(_BR)) for t in toks))):
            return i, int(m.group(1)), int(m.group(2)), 1
        if _SPECIAL_TAG.match(low):
            return i, None, None, 1
        if low in _SEASON_WORDS and i + 1 < len(toks) and re.fullmatch(r"\d{1,2}", toks[i + 1].strip("-")):
            return i, int(toks[i + 1].strip("-")), None, 2
        if low in _EP_WORDS and i + 1 < len(toks):
            nxt = toks[i + 1]
            nxt_num = nxt.strip("-")
            if not nxt.startswith(_BR) and re.fullmatch(r"0*\d{1,4}(?:v\d)?", nxt_num, re.I):
                ep_val = int(re.sub(r"v\d$", "", nxt_num, flags=re.I))
                if not _valid_year(nxt_num):
                    return i, None, ep_val, 2
        if low == "episode" and i + 1 < len(toks):
            nxt = toks[i + 1]
            nxt_num = nxt.strip("-")
            if not nxt.startswith(_BR) and re.fullmatch(r"\d{2,4}(?:v\d)?", nxt_num, re.I) and not _valid_year(nxt_num):
                return i, None, int(re.sub(r"v\d$", "", nxt_num, flags=re.I)), 2
        if re.fullmatch(r"0*\d{1,4}\.?", low) and i + 1 < len(toks) and toks[i + 1].lower().strip("-") in _EP_WORDS:
            return i, None, int(low.rstrip(".")), 2
    return None


def looks_like_series(text: str) -> bool:
    """For what people type into the search box: 'friends s01', 'show season 2', 'S01E03'."""
    return (_series_tag(normalize(text).split(), lead_nxnn=False) is not None
            or _SERIES_PACK_RE.search(text) is not None
            or _SEASON_RANGE_RE.search(text) is not None)


def _is_tech(low: str) -> bool:
    flat = low.replace("-", "")
    return bool(_RES.match(low) or low in ("4k",) or flat in _SOURCES or flat in _CODECS or flat in _OTHER_TECH
                or _SXXEYY.match(low) or _S_S_TYPO.match(low) or _SONLY.match(low)
                or _EONLY.match(low) or _NXNN.match(low))


def _reviewed_dated_shape(name):
    """Repair exact, observed malformed title/date boundaries only."""
    # Numbered Matrix collection: all three numbers and years must agree.
    for number, body, year, title in (
        ("01",r"The MATRIX - Movie",1999,"The Matrix"),
        ("02",r"The Matrix - RELOADED",2003,"The Matrix Reloaded"),
        ("03",r"The Matrix - REVOLUTIONS",2003,"The Matrix Revolutions"),
    ):
        m=re.match(rf"(?i)^{number}\. {body} \({year} - (\d{{3,4}}p BluRay)\)$",name)
        if m:
            return f"{title} ({year}) {m[1]}"
    name=re.sub(r"(?i)^(The[ ._]+Lord[ ._]+Of[ ._]+(?:The[ ._]+)?Rings[ ._]+(?:The[ ._]+)?Fellowship[ ._]+Of[ ._]+The[ ._]+Ring)2001(?=[ ._@]|$)",r"\1 2001",name)
    name=re.sub(r"(?i)^(The[ ._]+Matrix[ ._]+Revolutions[ ._]+)2003English$",r"\g<1>2003 English",name)
    name=re.sub(r"(?i)^(The Silence of the Lambs) \(1991 English$",r"\1 (1991) English",name)
    name=re.sub(r"(?i)^(The[ ._]+Silence[ ._]+Of[ ._]+The[ ._]+Lambs[ ._]+)1991© Telegram movies$",r"\g<1>1991",name)
    return name


def _parse(raw: str, name: str, rules=None) -> Parsed:
    name = name.strip()
    ext = None
    m = _EXT.search(name)
    if m and m.group(1).lower() in _STRIP_EXTS:
        ext, name = m.group(1).upper(), name[:m.start()]
    name = _reviewed_dated_shape(name)
    # Observed explicit release-year labels; not generic bracket/handle stripping.
    name = re.sub(r"(?i)\(\s*movie[ ._-]+((?:19|20)\d{2})\s*\)",
                  lambda m: "(" + m[1] + ")" if _valid_year(m[1]) else m[0], name)
    name = re.sub(r"(?i)(?<=\w)[ ._-]+@YTSmovies[ ._-]+((?:19|20)\d{2})$",
                  lambda m: " (" + m[1] + ")" if _valid_year(m[1]) else m[0], name)
    # A missing closing bracket before explicit language + quality metadata.
    name = re.sub(r"(?i)\(\s*((?:19|20)\d{2})(?=\s+\[(?:Tamil|Telugu|Malayalam|Hindi|Kannada|English)(?:[+ /_-]+(?:Tamil|Telugu|Malayalam|Hindi|Kannada|English))*\]\s+\d{3,4}p\b)",
                  lambda m: "(" + m[1] + ")" if _valid_year(m[1]) else m[0], name)
    # Preserve a split release-group spelling only in a technical suffix.
    group_match = _RARBG_SUFFIX.search(name)
    if group_match and _RELEASE_CUE.search(name[:group_match.start()]):
        name = name[:group_match.start()] + "RARBG" + name[group_match.end():]
    name = _GLUED_TECH_YEAR.sub(lambda m: m.group(1) + " " if _valid_year(m.group(1)) else m.group(0), name)
    name = _GLUED_RELEASE_YEAR.sub(lambda m: m.group(1) + " " + m.group(2) if _valid_year(m.group(1)) else m.group(0), name)
    # Strip trailing "@handle-duplicate.title.year..." when title+year already appears before @handle
    dup_m = re.match(r"^(.*?\b(?:19|20)\d{2}\b[^@]*?)@\w+[-–—_](.+)$", name)
    if dup_m:
        head_words = re.findall(r"[A-Za-z0-9]{3,}", dup_m.group(1))
        tail_words = re.findall(r"[A-Za-z0-9]{3,}", dup_m.group(2))
        if tail_words and any(tail_words[0].lower() == w.lower() for w in head_words):
            name = dup_m.group(1) + " " + dup_m.group(2)[len(tail_words[0]):]
    # Preserve a leading underscore-containing @prefix. It is only removed by
    # strip_custom_promos when the admin explicitly adds it with /addpromo.
    lead_underscore_handle = re.match(r"^\s*@[A-Za-z0-9_]+(?=[-–—.:|_\s]|$)", name)
    if lead_underscore_handle and "_" in lead_underscore_handle.group(0):
        prefix = name[:lead_underscore_handle.end()].lstrip()
        rest = _HANDLE.sub(" ", name[lead_underscore_handle.end():])
        name = prefix.lstrip("@") + rest
    else:
        name = _HANDLE.sub(" ", name)                  # trailing/interior @handles are still removed
    name = re.sub(r"(?<=\d)\.(?=\d+\s?(?:gb|mb|kb|tb)\b)", _DOT, name, flags=re.I)    # 1.4GB stays one piece
    series_cue = bool(
        _SERIES_PACK_RE.search(name)
        or _SEASON_RANGE_RE.search(name)
        or _TR_BOLUM_RE.search(name)
        or (_LEAD_ZERO_EP_RE.match(name) and not re.search(r"\b(?:19|20)\d{2}\b", name))
    )
    name = _BRACKET_YEAR.sub(lambda mm: f" {_BR}{mm.group(1)} ", name)
    refs: list[str] = []

    def stash(mm):
        content = mm.group(1).strip()
        cleaned = re.sub(r"[._+~-]", " ", content).split()
        if _series_tag(cleaned) is not None or any(
            _SPECIAL_TAG.match(x.lower()) or _SPECIAL_BARE_WORD.match(x.lower()) for x in cleaned
        ):
            return f" {content} "
        refs.append(content)
        return f" {_REF}{len(refs) - 1} "
    name = _BRACKET_ANY.sub(stash, name)
    name = re.sub(r"[._+~]", " ", name)
    toks = [t for t in name.split() if t.strip("-–—")]
    while len(toks) > 1 and toks[-1].lower() in _STRIP_EXTS:          # a literal "mkv" word at the end
        ext = ext or toks[-1].upper()
        toks.pop()
    tag = _series_tag(toks)
    if not tag:
        # Catch bracketed "[OVA]"/"[ONA]"/"[OAD]" without matching bare title words like "Ona"
        for btok in re.findall(r"\[([^\]]+)\]", raw):
            if any(_SPECIAL_BARE_WORD.match(w.lower()) for w in re.split(r"[\s._-]+", btok.strip())):
                series_cue = True
                break
    kind, season, episode = ("series", tag[1], tag[2]) if tag else ("series" if series_cue else "movie", None, None)
    if tag and tag[0] == 0 and len(toks) > tag[3]:                                  # "S01E01 Better Call Saul ..."
        toks = toks[tag[3]:]
    lead_year = None
    if len(toks) > 1 and toks[0].startswith(_BR) and _valid_year(toks[0][1:]):      # "(1987) Title ..."
        if _is_tech(toks[1].lower()):                    # "(2007) 720p": the title must be elsewhere
            return Parsed(raw=raw, title="")
        lead_year, toks = int(toks[0][1:]), toks[1:]

    from film_rules import active_markers
    custom_markers = active_markers(rules)
    # 1) first technical token after the title's first word ends the title
    tech_idx = None
    for i, tok in enumerate(toks):
        if i == 0 or tok.startswith(_REF):
            continue
        low = tok.lower().strip("-")
        flat = low.replace("-", "")
        if (_SXXEYY.match(low) or _S_S_TYPO.match(low) or _SONLY.match(low) or _EONLY.match(low) or _NXNN.match(low)
                or (low in _SEASON_WORDS and i + 1 < len(toks) and re.fullmatch(r"\d{1,2}", toks[i + 1].strip("-")))
                or _RES.match(low) or low == "4k" or flat in _SOURCES or flat in _CODECS
                or (flat in _OTHER_TECH and flat not in custom_markers[1] and (flat != "untouched" or not any(_valid_year(t.lstrip(_BR)) for t in toks[i+1:]))) or flat in custom_markers[0] or _SIZE.match(low)):
            tech_idx = i
            break

    # 2) pick the release year
    strong_idx = next((i for i, t in enumerate(toks) if i > 0 and not t.startswith(_REF) and (
        _RES.match(t.lower()) or t.lower() == "4k" or t.lower().replace("-", "") in _SOURCES
        or t.lower().replace("-", "") in _CODECS or _SXXEYY.match(t) or _SONLY.match(t) or _EONLY.match(t) or _NXNN.match(t))), None)
    limit = strong_idx if strong_idx is not None else len(toks)
    bracketed = [i for i, t in enumerate(toks) if t.startswith(_BR) and i > 0 and _valid_year(t[1:])]
    plain = [i for i, t in enumerate(toks) if 0 < i < limit and not t.startswith((_BR, _REF)) and _valid_year(t)]
    year_idx = bracketed[-1] if bracketed else (plain[-1] if plain else None)
    year = int(toks[year_idx].lstrip(_BR)) if year_idx is not None else lead_year

    if toks and toks[0].startswith(_BR):            # "(2007) 720p": nothing before the year
        return Parsed(raw=raw, title="")
    ends = [x for x in (tech_idx, year_idx) if x is not None]
    boundary = min(ends) if ends else len(toks)
    title_toks = [t.lstrip(_BR) for t in toks[:boundary] if not t.startswith(_REF)]

    tags: list[str] = []
    langs: list[str] = []

    def add_tag(t: str) -> None:
        if t not in tags:
            tags.append(t)

    def add_lang(l: str) -> None:
        if l not in langs:
            langs.append(l)

    if boundary < len(toks) and toks[boundary].lower() in ("dubbed", "dub") and len(title_toks) > 1 \
            and title_toks[-1].lower() in _LANGS:                         # "Adam Hindi Dubbed 2019"
        add_lang(_LANGS[title_toks.pop().lower()])
    while title_toks and title_toks[-1].lower() in ("dubbed", "dub"):
        title_toks.pop()
        add_tag("Dubbed")
        if title_toks and title_toks[-1].lower() in _LANGS and len(title_toks) > 1:
            add_lang(_LANGS[title_toks.pop().lower()])
    title = " ".join(title_toks).strip(" -–—:")
    if not title and toks and toks[0].startswith(_REF):                  # "[REC] (2007)": the bracket IS the title
        title = refs[int(toks[0][1:])]

    # 3) metadata lives in the tail only, so "Hindi Medium" keeps its title
    resolution = source = codec = None
    group: str | None = None
    unknown: list[str] = []
    tail: list[tuple[str, bool]] = []          # (token, is hyphen-suffix candidate)
    for tok in toks[boundary:]:
        if tok.startswith(_REF):
            seg = refs[int(tok[1:])]
            low = seg.lower()
            words = [w for w in re.split(r"[^a-z0-9]+", low) if w]
            if "." in seg and _DOMAIN_FULL.fullmatch(seg):
                group = re.sub(r"(?i)^www\.", "", seg)
            elif words and all(_known(w) for w in words):
                for w in words:
                    if w in _LANGS:
                        add_lang(_LANGS[w])
                    if w in _TAGS:
                        add_tag(_TAGS[w])
            elif _valid_group(_clean_group(seg)):
                group = _clean_group(seg)
            continue
        low = tok.lstrip(_BR).lower().strip("-")
        if "-" in low and not _known(low):
            parts = [p for p in low.split("-") if p]
            orig = [p for p in tok.lstrip(_BR).strip("-").split("-") if p]
            for j, (p, o) in enumerate(zip(parts, orig)):
                tail.append((o, j == len(parts) - 1 and len(parts) > 1 and _known(parts[0])))
        else:
            tail.append((tok.lstrip(_BR).strip("-"), False))

    # "Pahe" + "in", "www" + "phonofilm" + "net": a site name after the title is promo, so join it up
    merged: list[tuple[str, bool]] = []
    i = 0
    while i < len(tail):
        tok, hy = tail[i]
        nxt = tail[i + 1][0].lower() if i + 1 < len(tail) else ""
        if nxt in _TLDS and re.search(r"[A-Za-z]", tok) and not _known(tok.lower()) and tok.lower() != "www":
            if merged and merged[-1][0].lower() == "www":
                merged.pop()
            merged.append((f"{tok}.{nxt}", True))
            i += 2
        else:
            merged.append((tok, hy))
            i += 1
    tail = merged
    # Tokenised WEB DL (including TRUE WEB DL) is one release source.
    tail = [("web-dl", False) if tok.lower() == "web" and i+1 < len(tail) and tail[i+1][0].lower() == "dl" else (tok, hy) for i, (tok, hy) in enumerate(tail)]

    # Only label audio channels from the technical tail, not the movie title.
    audio_tail = " ".join(tok.lower() for tok, _ in tail)
    for hit in re.finditer(r"\b(ddp|aac)[ -]?(5|2)[ ._-]+(1|0)\b", audio_tail):
        fmt, major, minor = hit.groups()
        if (major, minor) in (("5", "1"), ("2", "0")):
            add_tag(f"{ {'ddp':'DDP','dd':'DD','aac':'AAC'}[fmt]} {major}.{minor}")
    hy_group = None
    for idx, (tok, hy) in enumerate(tail):
        low = tok.lower()
        flat = low.replace("-", "")
        if resolution is None and (_RES.match(low) or low in ("4k", "uhd")):
            resolution = "2160p" if low in ("4k", "uhd") else low
        elif source is None and flat in _SOURCES:
            source = _SOURCES[flat]
        elif codec is None and flat in _CODECS:
            codec = _CODECS[flat]
        if flat in _LANGS:
            add_lang(_LANGS[flat])
        if flat in _TAGS:
            add_tag(_TAGS[flat])
        if hy and not _known(low) and _valid_group(tok):
            hy_group = tok
        elif not _known(low) and flat not in custom_markers[0]:
            unknown.append(tok if idx != len(tail) - 1 else tok + "\x02")   # \x02 = was the last token

    if group is None:
        group = hy_group
    if group is None and unknown and unknown[-1].endswith("\x02"):
        cand = unknown[-1][:-1]
        if _valid_group(cand):
            group = cand
    if group is not None and not _valid_group(group) and not _DOMAIN_FULL.fullmatch(group) \
            and not re.fullmatch(r"[\w-]+\.[a-z]{2,5}", group, re.I):
        group = None

    return Parsed(raw=raw, title=_smart_case(title), year=year, kind=kind,
                  season=season, episode=episode, resolution=resolution,
                  source=source, codec=codec, languages=tuple(langs), group=group,
                  tags=tuple(tags), ext=ext)


def parse_filename(raw: str, promos=(), rules=None) -> Parsed:
    """Parse one filename. Falls back to the unstripped name if cleaning ate the title
    (e.g. '[REC] (2007)')."""
    from multipart_release import split_part, dated_archive_stem
    part = split_part(raw)
    if part:
        from dataclasses import replace
        from film_rules import title_exception
        dated = dated_archive_stem(part)
        parse_name = f"{dated[0]} ({dated[1]}).rar" if dated else part.parse_name
        parsed = replace(parse_filename(parse_name, promos, rules), raw=raw, ext="SPLIT")
        exception = title_exception(raw, rules)
        return replace(parsed, title=exception[0], year=exception[1]) if exception else parsed
    if _OPAQUE_CAMERA.fullmatch(re.sub(r"(?i)\.[a-z0-9]{2,4}$", "", raw.strip())):
        return Parsed(raw=raw, title="", ext=raw.rsplit(".", 1)[-1].upper() if "." in raw else None)
    series_name = reviewed_series_filename(raw)
    parsed = _parse(raw, _strip_promo(series_name if series_name is not None else raw, promos=promos), rules)
    if not parsed.title:
        parsed = _parse(raw, raw, rules)
    from film_rules import title_exception, reviewed_title_alias
    exception = title_exception(raw, rules)
    if exception:
        from dataclasses import replace
        parsed = replace(parsed, title=exception[0], year=exception[1])
    elif parsed.kind=="movie" and parsed.year is not None:
        canonical=reviewed_title_alias(parsed.title,parsed.year)
        if canonical:
            from dataclasses import replace
            parsed=replace(parsed,title=canonical)
    # Explicit subtitle-language label alone is not a film title. Restrict
    # this to undated subtitle files; compatible caption evidence can still
    # recover a title, and a manual exception always wins.
    if not exception and parsed.year is None and (parsed.ext or "").lower() in SUB_EXTS:
        label=re.fullmatch(r"(?i)subtitles?\s*:\s*([A-Za-z]+)",parsed.title.strip())
        if label and label[1].lower() in _LANGS:
            from dataclasses import replace
            parsed=replace(parsed,title="")
    return parsed


_OPAQUE_CAMERA = re.compile(r"(?i)^(?:video|vid|img|dsc|mov)[\s_-]+(?:\d{4}[-_ ]\d{2}[-_ ]\d{2}[\s_-]+\d{2}[-_ ]\d{2}[-_ ]\d{2}|\d{8}[\s_-]+\d{6})(?:[\s_-]+\d+)?$")
_JUNK = re.compile(r"^(?:video|document|file|audio|img|vid)[\s_-]*\d*$|^movie(?:[\s_-]*\d*)$", re.I)
_TECH_TITLE = re.compile(r"(?i)^(?:\d{3,4}p|4k|x26[45]|h26[45]|hevc|web[- ]?dl|bluray|aac)(?:\s+(?:\d+|nf|english|subtitle|subtitles|aac|hevc|hdr|x26[45]))*$")


def is_junk(title: str) -> bool:
    """Generic names like 'Video 123' carry no title information."""
    return not title or (normalize(title) != "movie 43" and bool(_JUNK.fullmatch(title.strip()) or _TECH_TITLE.fullmatch(title.strip()) or _OPAQUE_CAMERA.fullmatch(title.strip())))


def caption_evidence(caption: str | None) -> str:
    """Bound stored caption evidence; skip promotional/URL lines and empty lines."""
    lines = []
    for line in str(caption or "")[:2048].splitlines():
        line = line.strip()
        if not line or re.search(r"(?i)https?://|(?:^|\s)@\w+|(?:^|\s)t\.me/|^\s*(?:join|subscribe|follow|downloaded from|uploaded by|powered by)\b", line):
            continue
        lines.append(line)
        if len(lines) >= 8:
            break
    return "\n".join(lines)[:512]


def parse_best(file_name: str | None, caption: str | None = None, promos=(), rules=None) -> Parsed:
    """Use compatible caption evidence without overriding an identifiable filename."""
    from dataclasses import replace
    from film_rules import title_exception
    parsed = parse_filename(file_name or "", promos=promos, rules=rules)
    if title_exception(file_name or "", rules):
        return parsed
    lines = caption_evidence(caption).splitlines()
    if not lines:
        return parsed
    # Explicit title labels are common; other descriptive fields are not titles.
    first = re.sub(r"(?i)^\s*(?:movie(?: name)?|film(?: name)?|title)\s*:\s*", "", lines[0])
    alt = parse_filename(first, promos=promos, rules=rules)
    good = not is_junk(alt.title) and not _known(alt.title.casefold()) and not re.match(r"(?i)^(?:quality|resolution|source|audio|languages?|codec|size|genre|rating|plot|description|year|runtime|duration|imdb|cast|director|country|release date|download)\s*:", first)
    if is_junk(parsed.title) and good:
        parsed = replace(alt, ext=parsed.ext or alt.ext,
                         kind="series" if parsed.kind=="series" else alt.kind,
                         season=parsed.season if parsed.season is not None else alt.season,
                         episode=parsed.episode if parsed.episode is not None else alt.episode)
    elif good and normalize(alt.title) == normalize(parsed.title) and (not parsed.year or not alt.year or parsed.year == alt.year):
        parsed = replace(parsed, year=parsed.year or alt.year,
                         kind="series" if "series" in (parsed.kind, alt.kind) else "movie",
                         season=parsed.season if parsed.season is not None else alt.season,
                         episode=parsed.episode if parsed.episode is not None else alt.episode,
                         resolution=parsed.resolution or alt.resolution, source=parsed.source or alt.source,
                         codec=parsed.codec or alt.codec, languages=parsed.languages or alt.languages,
                         tags=parsed.tags or alt.tags)
    elif good:
        # A conflicting caption title must not modify the filename's identity or metadata.
        return parsed
    if is_junk(parsed.title):
        return parsed
    # Only labelled technical fields; never parse synopsis/advertising as release metadata.
    for line in lines:
        match = re.match(r"(?i)^(quality|resolution|source|audio|language(?:s)?|codec|year)\s*:\s*(.{1,100})$", line)
        if not match:
            continue
        key, value = match.group(1).lower(), match.group(2)
        if key == "year" and not parsed.year and re.fullmatch(r"(?:19|20)\d{2}",value.strip()):
            parsed = replace(parsed, year=int(value.strip()))
        elif key != "year":
            tech = parse_filename("EvidenceFilm 2000 " + value, promos=promos, rules=rules)
            parsed = replace(parsed, resolution=parsed.resolution or (tech.resolution if key in ("quality","resolution") else None),
                             source=parsed.source or (tech.source if key in ("quality","source") else None),
                             codec=parsed.codec or (tech.codec if key == "codec" else None),
                             languages=parsed.languages or (tech.languages if key in ("audio","language","languages") else ()))
    return parsed


def human_size(n: int | None) -> str:
    if not n:
        return "?"
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.0f} {unit}" if size >= 100 else f"{size:.1f} {unit}"
        size /= 1024
    return "?"


def label_of(resolution: str | None, source: str | None, size: int | None,
             languages: tuple[str, ...] | list[str] = (), codec: str | None = None) -> str:
    """One-line summary: '1080p · WEB-DL · x265 · 1.8 GB · Hindi'."""
    bits = [resolution, source, codec, human_size(size), ", ".join(languages) or None]
    return " · ".join(b for b in bits if b)


def detail_lines(res, src, codec, size, langs, tags, ext, group) -> tuple[str, str]:
    """Two lines for a version: quality/size, then language, tags, format, encoder."""
    if (ext or "").lower() in SUB_EXTS:
        first = " · ".join(b for b in ("Subtitles", ext.upper(), human_size(size)) if b)
    else:
        first = " · ".join(b for b in (res, src, codec, human_size(size)) if b)
    second = " · ".join(b for b in (", ".join(langs) or None, *tags,
                                    ext.upper() if ext and (ext.lower() not in SUB_EXTS) else None,
                                    f"by {group}" if group else None) if b)
    return first, second


def button_label(res, src, codec, size, langs, tags, ext, group) -> str:
    """One line for a version button, most important first so a cut-off end loses only the encoder:
    '895 MB · 720p · BluRay · x265 · Hindi · Dubbed · MKV · GalaxyRG'."""
    if (ext or "").lower() in SUB_EXTS:
        bits = ["Subtitles", ext.upper(), human_size(size) if size else None, ", ".join(langs) or None, group]
    else:
        bits = [human_size(size) if size else None, res, src, codec, ", ".join(langs) or None, *tags,
                ext.upper() if ext else None, group]
    return " · ".join(b for b in bits if b)


def variant_label(p: Parsed, size: int | None) -> str:
    return label_of(p.resolution, p.source, size, p.languages, p.codec)


_QUERY_NOISE_RE = re.compile(
    r'(?i)\b(?:part\s*(?:[1-9]|one|two|three|four|i{1,3}|iv|v|vi{0,3}|ix|x)|'
    r'pt\s*[1-9]|movie|film|cinema|full\s*movie|free|download|hd|rip|cam|dvd)\b'
)

_ROMAN_MAP = {
    'ii': '2', 'iii': '3', 'iv': '4', 'v': '5',
    'vi': '6', 'vii': '7', 'viii': '8', 'ix': '9', 'x': '10'
}

def clean_query_retry(text: str) -> list[str]:
    """Generates fallback candidate queries when primary search finds nothing."""
    candidates = []
    cleaned = _QUERY_NOISE_RE.sub(' ', text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if cleaned and cleaned.lower() != text.lower():
        candidates.append(cleaned)

    words = text.split()
    converted = [_ROMAN_MAP.get(w.lower(), w) for w in words]
    cand_roman = " ".join(converted)
    if cand_roman.lower() != text.lower() and cand_roman not in candidates:
        candidates.append(cand_roman)

    if cleaned:
        words_cl = cleaned.split()
        converted_cl = [_ROMAN_MAP.get(w.lower(), w) for w in words_cl]
        cand_cl_roman = " ".join(converted_cl)
        if cand_cl_roman.lower() != text.lower() and cand_cl_roman not in candidates:
            candidates.append(cand_cl_roman)

    return candidates

