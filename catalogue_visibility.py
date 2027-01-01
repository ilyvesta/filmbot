"""Reviewed discovery exclusions; not file moves, redirects, or deletions."""
from pathlib import Path
import json
import re

MIN_CANONICAL_FILES = 10

def load_rules(path=None):
    rows = json.loads(Path(path or Path(__file__).with_name("catalogue-suppression.json")).read_text())
    ids=set()
    for r in rows:
        if (not re.fullmatch(r"[0-9a-f]{10}",r["source"]) or
                not re.fullmatch(r"[0-9a-f]{10}",r["target"]) or
                r["source"]==r["target"] or r["source"] in ids or
                type(r["target_year"]) is not int or not r["title"] or not r["target_title"] or
                ("max_source_files" in r and (type(r["max_source_files"]) is not int or r["max_source_files"]<1))):
            raise ValueError("Invalid reviewed catalogue exclusion")
        ids.add(r["source"])
    if any(r["target"] in ids for r in rows):
        raise ValueError("Excluded canonical target")
    return {r["source"]:r for r in rows}
