"""Offline TMDB movie identity evidence. The bot never calls TMDB.

The manifest is inert until reviewed and installed. Each mapping is restricted
to an existing yearless identity, its exact same-title dated counterpart, and
a frozen snapshot of source file identities. No popularity-based matching.
"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path
from index import film_id
from normalize import normalize
from parse import parse_filename, VIDEO_EXTS, SUB_EXTS, is_junk

MANIFEST = Path(__file__).with_name("verified-movie-identities.json")
MAX_MAPPINGS = 10000
MAX_SOURCE_FILES = 500
ID = re.compile(r"[0-9a-f]{10}")

def source_digest(rows):
    values = sorted((str(r["_id"]), str(r.get("n", "")), str(r.get("x") or ""),
                     int(r.get("z") or 0), int(r.get("c") or 0), int(r.get("m") or 0), str(r.get("cap") or ""))
                    for r in rows)
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def explicit_evidence(doc, title, year, promos=()):
    """Use filename evidence only; never promote a generic caption or popularity."""
    name = doc.get("n", "")
    p = parse_filename(name, promos=promos)
    return (p.kind == "movie" and not is_junk(p.title)
            and normalize(p.title) == normalize(title) and p.year == year
            and (p.ext or "").lower() in VIDEO_EXTS | SUB_EXTS)

def video_evidence(doc, title, year, promos=()):
    return ((str(doc.get("x") or "").lower() in VIDEO_EXTS
             or (parse_filename(doc.get("n",""), promos=promos).ext or "").lower() in VIDEO_EXTS)
            and explicit_evidence(doc, title, year, promos))

def validate_manifest(obj):
    if not isinstance(obj, dict) or obj.get("schema") != 1 or not isinstance(obj.get("mappings"), list):
        raise ValueError("Invalid movie identity manifest")
    if len(obj["mappings"]) > MAX_MAPPINGS:
        raise ValueError("Too many movie identity mappings")
    out = {}
    for row in obj["mappings"]:
        if not isinstance(row, dict) or row.get("verified") is not True:
            raise ValueError("Unreviewed movie identity mapping")
        title, year = row.get("title"), row.get("year")
        source, target = row.get("source"), row.get("target")
        if not isinstance(title, str) or not normalize(title) or len(title) > 160:
            raise ValueError("Invalid movie title")
        if type(year) is not int or not 1888 <= year <= 2100:
            raise ValueError("Invalid movie year")
        if (source != film_id(normalize(title), None) or target != film_id(normalize(title), year)
                or source == target or source in out):
            raise ValueError("Invalid movie identity IDs")
        if type(row.get("tmdb_id")) is not int or row["tmdb_id"] <= 0:
            raise ValueError("Missing TMDB identity")
        if not re.fullmatch(r"[0-9a-f]{64}", str(row.get("source_digest", ""))):
            raise ValueError("Invalid evidence fingerprint")
        if type(row.get("source_count")) is not int or not 1 <= row["source_count"] <= MAX_SOURCE_FILES:
            raise ValueError("Invalid source count")
        if row.get("evidence") != "unique_exact_tmdb_title_year_and_all_source_filenames":
            raise ValueError("Unsupported movie identity evidence")
        out[source] = dict(row)
    if any(r["target"] in out for r in out.values()):
        raise ValueError("Chained movie identities are not permitted")
    return out

def read_manifest(path=MANIFEST):
    if not path.exists():
        return {}
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Movie identity manifest exceeds size limit")
    return validate_manifest(json.loads(path.read_text(encoding="utf-8")))

def verified_source(row, source, target, files, target_files, promos=()):
    if not source or not target or source.get("locked") or target.get("locked"):
        return False
    title, year = row["title"], row["year"]
    return (source["_id"] == row["source"] and target["_id"] == row["target"]
            and normalize(source.get("t")) == normalize(title)
            and normalize(target.get("t")) == normalize(title)
            and source.get("y") is None and target.get("y") == year
            and len(files) == row["source_count"] and source_digest(files) == row["source_digest"]
            and all(explicit_evidence(f, title, year, promos) for f in files)
            and any(video_evidence(f, title, year, promos) for f in files)
            and any(video_evidence(f, title, year, promos) for f in target_files))

def exact_tmdb_match(title, year, candidates):
    """Require exactly one exact normalized title across every returned page.
    Multiple productions sharing a name are review-only even if one year fits.
    """
    matches = {r["id"]: r for r in candidates
               if type(r.get("id")) is int and r["id"] > 0 and
               normalize(title) in {normalize(r.get("title")), normalize(r.get("original_title"))}}
    if len(matches) != 1:
        return None
    item = next(iter(matches.values()))
    return item if str(item.get("release_date", ""))[:4] == str(year) else None
