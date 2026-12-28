"""Recognize split release filenames; never infer pairing from title or size."""
from dataclasses import dataclass
from hashlib import sha256
import re

_VIDEO = r"mkv|mp4|avi|mov|wmv|webm|m4v|mpg|mpeg|ts|flv|3gp|vob|divx"
_NUMBERED = re.compile(rf"^(.+\.(?:{_VIDEO}|zip|rar|7z))\.([0-9]{{3}})$", re.I)
_RAR = re.compile(r"^(.+)\.part([0-9]+)\.rar$", re.I)
_ZIP = re.compile(r"^(.+)\.z([0-9]{2})$", re.I)

@dataclass(frozen=True)
class Part:
    base: str
    number: int
    style: str
    parse_name: str

    @property
    def key(self):
        return self.style, self.base

    @property
    def label(self):
        return sha256((self.style + "\0" + self.base).encode()).hexdigest()[:10].upper()


def split_part(name):
    name = name or ""
    m = _NUMBERED.fullmatch(name)
    if m and int(m[2]) > 0:
        base = m[1]
        style = "archive" if base.lower().endswith((".zip", ".rar", ".7z")) else "raw"
        return Part(base, int(m[2]), style, base)
    m = _RAR.fullmatch(name)
    if m and int(m[2]) > 0:
        return Part(m[1], int(m[2]), "rar", m[1] + ".rar")
    m = _ZIP.fullmatch(name)
    if m and int(m[2]) > 0:
        return Part(m[1], int(m[2]), "zip", m[1] + ".zip")
    return None


def matching_parts(rec, records):
    """Return unambiguous exact-name companions only; duplicates suppress all links."""
    part = split_part(rec.name)
    if not part:
        return [], False
    found = {part.number: rec}
    for other in records:
        if other.uid == rec.uid or other.film != rec.film:
            continue
        p = split_part(other.name)
        if not p or p.key != part.key:
            continue
        if p.number in found:
            return [], True
        found[p.number] = other
    return sorted(((n, r) for n, r in found.items() if r.uid != rec.uid), key=lambda x: x[0]), False


def instructions(part):
    if part.style == "raw":
        return "Keep all matching parts in one folder. Use a file joiner starting with .001; play the joined video. Renaming a part does not join it."
    if part.style == "zip":
        return "Keep all matching .zNN volumes and the matching final .zip in one folder; open the .zip in an archive app and extract. Do not rename."
    return "Keep all matching archive parts in one folder. Open the first volume in a compatible archive app and extract. Do not rename."
