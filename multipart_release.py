"""Recognize split release filenames; never infer pairing from title or size."""
from dataclasses import dataclass
from hashlib import sha256
import re

_VIDEO = r"mkv|mp4|avi|mov|wmv|webm|m4v|mpg|mpeg|ts|flv|3gp|vob|divx"
_NUMBERED = re.compile(rf"^(.+\.(?:{_VIDEO}|zip|rar|7z))\.([0-9]{{3}})$", re.I)
_RAR = re.compile(r"^(.+)\.part([0-9]+)\.rar$", re.I)
_PHONOFILM_ARCHIVE = re.compile(r"([a-z0-9]+(?:-[a-z0-9]+)*)-(\d{4})-phonofilm", re.I)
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


def dated_archive_stem(part):
    """A provider-specific, explicitly dated RAR stem, not a generic slug guess."""
    m = _PHONOFILM_ARCHIVE.fullmatch(part.base) if part.style == "rar" else None
    if not m or not 1888 <= int(m[2]) <= 2100:
        return None
    return m[1].replace("-", " "), int(m[2])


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
    intro = "This video was split because of Telegram's file size limit."
    if part.style == "raw":
        return intro + " Download all parts to one folder. In a file-joining app (e.g. 7-Zip on Windows), select part 001 and choose Combine files. Play the resulting video."
    if part.style == "zip":
        return intro + " Download all parts and the final ZIP to one folder. Open the ZIP in a supported archive app and extract the video."
    return intro + " Download all parts to one folder. Open the first part in an archive app and extract the video."
