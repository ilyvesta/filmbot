"""Prefer a compatible extended release name without changing source identity."""
import re
_EXT=re.compile(r"\.(mkv|mp4|avi|m4v|mov|webm|ts)$",re.I)
_TECH=re.compile(r"(?:x26[45]|h26[45]|hevc|avc|10bit|8bit|aac|ddp|atmos|hdr|dv|[268]ch|psa|pahe|web.?dl|webrip|bluray)",re.I)
def preferred_filename(name, caption):
    original=str(name or "").strip()
    ext=_EXT.search(original)
    if not ext:return original
    stem=original[:ext.start()]
    if not re.search(r"\b(?:\d{3,4}p|4k)\b",stem,re.I):return original
    best=original
    for line in str(caption or "").splitlines()[:8]:
        candidate=line.strip().strip("`")
        if not candidate or len(candidate)>500 or re.search(r"[@<>]|https?://|t\.me/|\b(?:join|subscribe|follow)\b",candidate,re.I):continue
        ce=_EXT.search(candidate)
        if ce and ce.group(1).lower()!=ext.group(1).lower():continue
        base=candidate[:ce.start()] if ce else candidate
        if not base.casefold().startswith(stem.casefold()) or len(base)<=len(stem):continue
        tail=base[len(stem):]
        if tail[0] not in ". _-":continue
        if not _TECH.search(tail):continue
        # Only accept a release-like suffix, never prose, URLs or unrelated titles.
        if not re.fullmatch(r"[A-Za-z0-9 ._+()\[\]-]+",tail) or len(tail)>100:continue
        if len(base+(ce.group() if ce else ext.group()))>len(best):
            best=base+(ce.group() if ce else ext.group())
    return best
