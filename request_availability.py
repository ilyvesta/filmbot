"""Conservative film request routing. Shared by submission and reconciliation.

An indexed title is not proof of a usable file. No Telegram fetch or write is
performed here. All requested attributes must be supported by the SAME file.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

from normalize import core_key, normalize
from parse import SUB_EXTS, VIDEO_EXTS, looks_like_series
from group_search import normalize_quality

# Reviewed request spellings; date is part of the identity. Do not silently
# apply generic fuzzy search corrections or relax an explicitly requested year.
REVIEWED = {
    "michael jackson 2026": ("Michael", 2026),
    "x men days of the future past": ("X-Men: Days of Future Past", 2014),
    "snakes in a plane": ("Snakes on a Plane", 2006),
    "cloned tyrone": ("They Cloned Tyrone", 2023),
    "dr strange madness multiverse": ("Doctor Strange in the Multiverse of Madness", 2022),
    "escape of alcatrez": ("Escape from Alcatraz", 1979),
    "eyes wide shot": ("Eyes Wide Shut", 1999),
    "people we hate in weddings": ("The People We Hate at the Wedding", 2022),
    "perks of being a wildflower": ("The Perks of Being a Wallflower", 2012),
    "dune part one": ("Dune", 2021),
    "kingsman 2017": ("Kingsman: The Golden Circle", 2017),
    "shooter 2007 with mark wahlberg": ("Shooter", 2007),
}
# Cross-catalogue review hints, not availability claims. A real film match
# takes priority, and these never auto-close old requests.
SERIES_HINTS = {
    "tulsa king", "spartacus house of ashur", "war between the land and the sea",
    "love through a prism", "pendragon cycle rise of the merlin", "marriagetoxin",
    "lanterns", "game of thrones", "black summer", "good trouble", "miracle workers",
    "hawaii five o", "hawaii five 0", "we are who we are", "campus drivers", "domina",
    "from", "merlin", "cia",
}
LANGS = {
    **{x: x for x in ("english", "hindi", "tamil", "telugu", "malayalam", "kannada",
                     "japanese", "korean", "chinese", "mandarin", "french", "spanish",
                     "portuguese", "german", "italian", "arabic", "russian", "turkish",
                     "bengali", "urdu", "punjabi", "hausa", "yoruba", "igbo", "pidgin",
                     "swahili", "thai", "indonesian", "vietnamese", "dutch", "polish")},
    "eng": "english", "hin": "hindi", "jpn": "japanese", "kor": "korean",
    "fra": "french", "fre": "french", "spa": "spanish", "mandarin": "chinese",
}
QUALITIES = r"(?:240p|360p|480p|540p|576p|720p|1080p|1440p|2160p|4k|uhd)"
CODECS = {"x264":"x264", "h264":"x264", "h 264":"x264", "avc":"x264",
          "x265":"x265", "h265":"x265", "h 265":"x265", "hevc":"x265", "av1":"av1"}
SOURCES = {"web dl":"webdl", "webdl":"webdl", "web rip":"webrip", "webrip":"webrip",
           "blu ray":"bluray", "bluray":"bluray", "bdrip":"bdrip", "brrip":"brrip",
           "hdrip":"hdrip", "hdtv":"hdtv", "dvdrip":"dvdrip", "remux":"remux",
           "hdtc":"hdtc", "hdts":"ts", "hdcam":"cam", "cam":"cam"}
EDITIONS = {"directors cut", "director cut", "extended", "extended cut", "uncut",
            "unrated", "remastered", "imax", "theatrical cut", "criterion", "dub",
            "dubbed", "dual audio", "multi audio", "hdr", "10 bit", "10bit"}
CONTAINERS = {"mp4", "mkv", "avi", "mov", "webm", "m4v"}
SUBS = {"subtitle", "subtitles", "sub", "subs", "srt", "ass", "vtt", "ssa", "esub", "esubs"}
YEAR = re.compile(r"(?:^|\s)((?:18[89]\d|19\d{2}|20\d{2}))$")
EXPLICIT_YEAR = re.compile(r"\(\s*((?:18[89]\d|19\d{2}|20\d{2}))\s*\)\s*$")
ISSUE = re.compile(r"\b(?:wont|cant|cannot|doesnt|does not|not)\s+(?:download|play|open|send|work|load|available|coming)|\b(?:broken|corrupt(?:ed)?|wrong (?:film|movie|audio|language|file)|no (?:audio|sound|subtitles)|out of sync|incomplete|missing (?:part|audio)|smaller|larger|under \d+|over \d+|\d+\s*(?:mb|gb)|file size|original audio|uncensored|clean audio|no watermark|without (?:ads|watermark))\b")
_GENERIC = {"movie", "film", "please", "different quality", "different version", "other version", "request",
            "another one", "thanks", "any", "anything", "download", "available", "quality", "version",
            "better", "better quality", "new version", "need it", "i want it", "send it", "same film"}

def _alternation(values):
    return "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))

_LANG = _alternation(LANGS)
_SUFFIX = re.compile(r"(?<!\w)(?:" + "|".join([
    QUALITIES, _alternation(CODECS), _alternation(SOURCES), _alternation(EDITIONS),
    _alternation(SUBS), _alternation(CONTAINERS), _LANG, r"audio", r"with", r"version", r"quality",
]) + r")$")

@dataclass
class Spec:
    title: str
    year: int | None = None
    quality: str | None = None
    codec: str | None = None
    source: str | None = None
    languages: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    subtitles: bool = False
    sub_formats: set[str] = field(default_factory=set)
    containers: set[str] = field(default_factory=set)
    manual: bool = False
    reason: str = ""

    @property
    def specific(self):
        return bool(self.quality or self.codec or self.source or self.languages or self.tags
                    or self.subtitles or self.containers or self.manual)

@dataclass
class Decision:
    state: str  # available | choose | allow | series | unready
    spec: Spec
    films: list = field(default_factory=list)

def _split_year(title):
    # Parenthesized years distinguish literal numeric title words.
    m = EXPLICIT_YEAR.search(title)
    title = core_key(normalize(title[:m.start()] if m else title))
    if m:
        return title, int(m.group(1))
    m = YEAR.search(title)
    if m and title[:m.start()].strip():
        return title[:m.start()].strip(), int(m.group(1))
    return title, None

def parse_request(text: str, *, literal=False) -> Spec:
    raw = str(text or "").strip()
    head, sep, tail = raw.partition(" — ")
    key = core_key(normalize(head))
    # Full, reviewed descriptions with actors/year among title words.
    if not sep and key in REVIEWED:
        return Spec(key)
    tokens = []
    if sep:
        remainder = normalize(tail)
    elif not literal:
        # Strip only a contiguous release-attribute suffix, not title words
        # in the middle. Explicit failure/size reports cannot be fulfilled
        # automatically, even if they contain a matching title.
        remainder = normalize(head)
        year_at_end = YEAR.search(remainder)
        if year_at_end and remainder[:year_at_end.start()].strip():
            before = remainder[:year_at_end.start()].strip()
            if _SUFFIX.search(before) and not before.endswith((" with", " version", " quality", " audio")):
                remainder = before
            else:
                year_at_end = None
        else:
            year_at_end = None
    else:
        remainder = ""
    while remainder:
        m = _SUFFIX.search(remainder)
        if not m:
            break
        tokens.insert(0, m.group())
        remainder = remainder[:m.start()].strip()
    if not sep and not literal and tokens and remainder:
        head = remainder + (" " + year_at_end.group(1) if year_at_end else "")
    elif not sep:
        tokens = []
    title, year = _split_year(head)
    spec = Spec(title, year, reason=tail if sep else " ".join(tokens))
    # Unknown explicit wording stays manual, never silently considered fulfilled.
    spec.manual = bool((sep and (remainder or not tokens)) or ISSUE.search(normalize(raw)))
    for t in tokens:
        if re.fullmatch(QUALITIES, t):
            q = normalize_quality(t)
            if spec.quality and spec.quality != q:
                spec.manual = True
            spec.quality = q
        elif t in CODECS:
            c = CODECS[t]
            if spec.codec and spec.codec != c:
                spec.manual = True
            spec.codec = c
        elif t in SOURCES:
            if spec.source and spec.source != SOURCES[t]:
                spec.manual = True
            spec.source = SOURCES[t]
        elif t in LANGS:
            spec.languages.add(LANGS[t])
        elif t in CONTAINERS:
            spec.containers.add(t)
        elif t in SUBS:
            spec.subtitles = True
            if t in ("srt", "ass", "ssa", "vtt"):
                spec.sub_formats.add(t)
            if t in ("esub", "esubs"):
                spec.languages.add("english")
        elif t in EDITIONS:
            spec.tags.add({"dub":"dubbed","director cut":"directors cut","extended cut":"extended","10bit":"10 bit"}.get(t,t))
    # Mixed audio and subtitle language requirements are not safely inferred
    # from the existing flat language tags.
    if spec.subtitles and (spec.containers or "audio" in tokens or "dubbed" in spec.tags or len(spec.languages)>1):
        spec.manual = True
    return spec

def generic_reason(reason: str) -> bool:
    key = normalize(reason)
    return (not key or key in _GENERIC
            or bool(re.fullmatch(r"(?:please )?(?:send|add|upload|give|request|need|want)(?: me)?(?: the| this| that| a)? (?:movie|film|it|one|version)(?: please)?", key))
            or bool(re.fullmatch(r"(?:another|other|different|better|new) (?:version|quality)(?: please)?", key))
            or key in {"i want it", "i need it", "i want this film", "i want this movie", "i need this film", "i need this movie"})


def valid_reason(reason: str) -> bool:
    key = normalize(reason)
    if generic_reason(reason) or len(reason)>120 or "\n" in reason or reason.startswith("/"):
        return False
    spec = parse_request("Example (2020) — " + reason)
    # Recognized attributes or a meaningful free-form problem/requirement.
    if spec.quality or spec.codec or spec.source or spec.languages or spec.tags or spec.subtitles or spec.containers:
        return True
    return bool(ISSUE.search(key) or re.search(
        r"\b(?:dolby(?: vision| atmos)?|atmos|aac|dts|hdr10|stereo|mono|surround|"
        r"5 1|7 1|black and white|colorized|colourised|aspect ratio|16 9|4 3|"
        r"commentary|audio description|descriptive audio|closed captions|open matte|workprint|festival (?:cut|version)|alternate (?:cut|ending)|restoration|"
        r"part [2-9]|disc [2-9]|wrong (?:cut|version)|missing (?:scenes|ending|intro)|"
        r"without (?:hardcoded|burned in|subtitles)|hardcoded subtitles|"
        r"original language|original cut|theatrical version|restored version)\b", key))


def _ext(rec):
    return (rec.ext or (rec.name.rsplit(".",1)[-1] if "." in rec.name else "")).lower().lstrip(".")

def confirmed(rec) -> bool:
    if rec.source_state in ("missing","mismatch") or not (rec.tg_file_id or rec.source_state == "verified"):
        return False
    return not re.search(r"(?:^|[ ._\-\[\]()])(?:sample|trailer|teaser|featurette)(?:[ ._\-\[\]()]|$)", rec.name, re.I)

def matches_file(spec: Spec, rec) -> bool:
    if spec.manual or not confirmed(rec):
        return False
    ext = _ext(rec)
    if ext not in (SUB_EXTS if spec.subtitles else VIDEO_EXTS):
        return False
    if spec.containers and ext not in spec.containers:
        return False
    if spec.sub_formats and ext not in spec.sub_formats:
        return False
    if spec.quality and normalize_quality(rec.res) != spec.quality:
        return False
    if spec.codec and CODECS.get(normalize(rec.codec), normalize(rec.codec)) != spec.codec:
        return False
    if spec.source and SOURCES.get(normalize(rec.src), normalize(rec.src).replace(" ","")) != spec.source:
        return False
    langs = {LANGS.get(normalize(l), normalize(l)) for l in rec.langs}
    if not spec.languages <= langs:
        return False
    tags = {normalize(t) for t in rec.tags}
    tags |= {"10 bit" for t in tags if t=="10bit"}
    if not spec.tags <= tags:
        return False
    return True

async def assess(ctx, text: str) -> Decision:
    # Generic phrases cannot be used as a "version" escape hatch.
    text = str(text or "").strip()
    head, sep, reason = text.partition(" — ")
    if sep and generic_reason(reason):
        text = head
    spec = parse_request(text)
    if not ctx.ready:
        return Decision("unready", spec)
    if not spec.title:
        return Decision("allow", spec)
    exact = ctx.index.exact_titles
    # Literal names win over suffix/year guesses (e.g. "November 1963",
    # "English", "Sample"). Parenthesized year is explicitly a release year.
    if " — " not in text and not EXPLICIT_YEAR.search(text):
        literal = await asyncio.to_thread(exact, core_key(normalize(text)))
        parsed_films = await asyncio.to_thread(exact, spec.title, spec.year)
        if literal and not spec.specific:
            spec = Spec(core_key(normalize(text)))
            films = literal
        elif literal and not parsed_films and not (spec.quality or spec.codec or spec.source
                                                   or spec.subtitles or spec.containers or spec.manual):
            # "The English" / "Extended" can be genuine title words.
            spec = Spec(core_key(normalize(text)))
            films = literal
        else:
            films = parsed_films
    else:
        films = await asyncio.to_thread(exact, spec.title, spec.year)
    if not films:
        cleaned = re.sub(r"^(?:please (?:add|upload|send)|can you (?:add|upload|send)|i (?:need|want)|please) +", "", spec.title)
        cleaned = re.sub(r" +(please|thanks|thank you)$", "", cleaned)
        if cleaned and cleaned != spec.title:
            films = await asyncio.to_thread(exact, cleaned, spec.year)
            if films:
                spec.title = cleaned
    if not films:
        alias = REVIEWED.get(spec.title) or REVIEWED.get(core_key(normalize(text)))
        if not alias and spec.year is not None:
            alias = REVIEWED.get(f"{spec.title} {spec.year}")
        if alias and spec.year in (None, alias[1]):
            films = await asyncio.to_thread(exact, *alias)
    if looks_like_series(text) and not films:
        return Decision("series",spec)
    if not films:
        # Don't divert a dated film request simply because a similarly named
        # show exists. The reviewed CIA/2026 and War/2025 requests are exceptions.
        series = spec.title in SERIES_HINTS and (spec.year is None or
                 (spec.title,spec.year) in {("cia",2026),("war between the land and the sea",2025)})
        return Decision("series" if series else "allow",spec)
    if spec.manual:
        return Decision("allow",spec,films)
    # An unqualified request cannot tell us which remake the user wants.
    # Check all physical identities; only collapse an undated shadow if
    # the sole dated identity has qualifying evidence and no other dated match.
    eligible = []
    for f in films:
        records = await ctx.store.film_files(f.id)
        if any(matches_file(spec,r) for r in records):
            eligible.append(f)
    if not eligible:
        return Decision("allow",spec,films)
    if len(films) > 1:
        dated = [f for f in films if f.year is not None]
        if len(dated)==1 and dated[0] in eligible and all(
            core_key(normalize(f.title)) == core_key(normalize(dated[0].title)) for f in films
        ):
            return Decision("available",spec,dated)
        return Decision("choose",spec,eligible)
    return Decision("available",spec,eligible)
