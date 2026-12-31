"""Persistent data. MongoStore talks to Atlas; MemoryStore is the same API in
plain dicts, used by the tests (and handy for a dry run)."""
from __future__ import annotations

import time
from datetime import date, timedelta
from dataclasses import dataclass
from typing import AsyncIterator

from parse import SUB_EXTS

DEFAULTS = {
    "force_sub": None, "force_subs": [], "auto_approve": True, "autodelete_min": 10, "result_ttl_min": 4, "protect": False, "groups": True,
    "group_mention_only": False, "group_max_len": 60, "group_silent_miss": True,
    "welcome": None, "about": None, "image": None, "page_images": {}, "links": [], "footer": "Join: @exivum",
    "picks": [], "picks_name": "Hand-picked", "curated_lists": [], "custom_promos": [], "index_series": False,
    "metadata_enabled": True, "posters_enabled": True,
    "series_bot": "Exivum_Series_Bot", "series_group": None, "summary_time": "08:00", "summary_last": None,
    "digest_enabled": False, "digest_auto": False, "digest_channel": None, "digest_channel_title": None,
    "digest_last_cutoff": None, "digest_post": None, "digest_cap": 15, "digest_footer": None,
    "digest_min_year": 2026, "digest_group_link": "https://t.me/+zS69fDk4SjczZDA0",
    "donate_methods": [], "donate_contact": None, "stars_enabled": True, "survey_active": True,
}


DEDUPE_BATCH = 50000      # /dedupe works in rounds this size so a huge clean-up can't fill the 512 MB of RAM
SKIP_CAP = 20000          # most records kept per skipped-file list (oldest are dropped)
SKIP_KINDS = ("unreadable", "series", "lookalike")


@dataclass
class FileRec:
    uid: str                      # Telegram file_unique_id: same file => same id, forever
    film: str                     # film id (see index.film_id)
    ch: int                       # channel the file lives in
    mid: int                      # message id in that channel (delivery = copy)
    size: int = 0
    res: str | None = None
    src: str | None = None
    langs: tuple[str, ...] = ()
    name: str = ""
    codec: str | None = None
    grp: str | None = None        # encoder / uploader (best guess from the filename)
    tags: tuple[str, ...] = ()
    ext: str | None = None
    caption: str = ""
    tg_file_id: str | None = None
    source_state: str | None = None   # last verified source observation, not delivery guarantee


def _meta(r: FileRec) -> dict:
    return {"z": r.size, "r": r.res, "s": r.src, "l": list(r.langs), "n": r.name,
            "k": r.codec, "g": r.grp, "t": list(r.tags), "x": r.ext, **({"cap": r.caption[:512]} if r.caption else {}),
            **({"tg_file_id":r.tg_file_id} if r.tg_file_id else {})}


def _doc(r: FileRec) -> dict:
    return {"f": r.film, "c": r.ch, "m": r.mid, **_meta(r), **({"source_state":"verified"} if r.tg_file_id else {})}


def _rec(d: dict) -> FileRec:
    return FileRec(d["_id"], d["f"], d["c"], d["m"], d.get("z", 0), d.get("r"), d.get("s"),
                   tuple(d.get("l", ())), d.get("n", ""), d.get("k"), d.get("g"),
                   tuple(d.get("t", ())), d.get("x"), d.get("cap", ""), d.get("tg_file_id"), d.get("source_state"))


def _today() -> str:
    return date.today().isoformat()


def dupe_key(film: str, size: int, ext: str | None, langs, name="", uid=None) -> tuple:
    """Same film + exact same byte size = the same file. Subtitles also need the same language, so two
    different-language subtitle files that happen to be the same size are never mistaken for twins."""
    from multipart_release import split_part
    if split_part(name) or (ext or "").upper() == "SPLIT":
        return (film, size, "multipart", uid or name)
    return (film, size, tuple(langs) if (ext or "").lower() in SUB_EXTS else None)


def _wall_display_name(user: dict, uid: int) -> str:
    name = str(user.get("wall_name") or user.get("name") or "").strip()
    if not name or name in (str(uid), f"User {uid}"):
        return "Supporter"
    return " ".join(name.split())[:60]


class MemoryStore:
    def __init__(self) -> None:
        self.files: dict[str, FileRec] = {}
        self.films: dict[str, dict] = {}
        self.users: dict[int, dict] = {}
        self.reqs: dict[str, dict] = {}
        self.miss: dict[str, dict] = {}
        self.cfg: dict = {}
        self.daily: dict[tuple[str, str], int] = {}
        self.dels: list[dict] = []
        self.reports: dict[str, dict] = {}
        self.skipped: dict[str, dict] = {}
        self.daily_stats: dict[str, dict] = {}
        self.stars_payments: dict[str, dict] = {}
        self.survey_totals: dict[str, dict] = {}
        self._clock = 0

    async def setup(self) -> None: ...
    async def ping(self) -> bool: return True

    async def iter_films(self) -> AsyncIterator[dict]:
        for fid, d in list(self.films.items()):
            yield {"fid": fid, "title": d["t"], "year": d["y"], "n": d["n"], "hits": d["h"],
                   "aliases": list(d["a"])}

    async def add_files(self, recs: list[FileRec], films: dict[str, tuple], recovery_channels=()) -> tuple[list[FileRec], int, list]:
        """(newly added, how many we already had, [(look-alike record, uid of the copy we kept)])"""
        new, known, look, seen = [], 0, [], {}
        have: dict[tuple, str] = {}
        for r in self.files.values():
            if r.size:
                have.setdefault(dupe_key(r.film, r.size, r.ext, r.langs, r.name, r.uid), r.uid)
        for r in recs:
            if r.uid in self.files:
                known += 1
                old = self.files[r.uid]
                for k in ("size", "res", "src", "langs", "name", "codec", "grp", "tags", "ext"):
                    setattr(old, k, getattr(r, k))
                if r.tg_file_id:old.tg_file_id=r.tg_file_id
                if r.caption:
                    old.caption = r.caption
                continue
            key = dupe_key(r.film, r.size, r.ext, r.langs, r.name, r.uid)
            if r.size and (key in have or key in seen) and not (r.ch in recovery_channels and r.tg_file_id):
                look.append((r, have.get(key) or seen[key]))
                continue
            if r.size:
                seen[key] = r.uid
            self.files[r.uid] = r
            new.append(r)
        now = int(time.time())
        for r in new:
            self._clock += 1
            d = self.films.setdefault(r.film, {"t": films[r.film][0], "y": films[r.film][1],
                                               "n": 0, "h": 0, "a": [], "ts": now})
            d["n"] += 1
        return new, known, look

    async def get_film(self, fid: str) -> dict | None:
        d = self.films.get(fid)
        return {"fid": fid, "title": d["t"], "year": d.get("y"), "n": d.get("n", 0),
                "hits": d.get("h", 0), "aliases": list(d.get("a", [])), "ts": d.get("ts", 0)} if d else None

    async def update_file_size(self, uid: str, size: int) -> None:
        r = self.files.get(uid)
        if r and size > 0:
            r.size = int(size)

    async def bulk_update_sizes(self, sizes: dict[str, int]) -> int:
        updated = 0
        for uid, sz in sizes.items():
            r = self.files.get(uid)
            if r and sz > 0:
                r.size = int(sz)
                updated += 1
        return updated

    async def iter_zero_size_files(self, batch_size: int = 200) -> AsyncIterator[list[FileRec]]:
        rows = sorted((r for r in self.files.values() if not r.size or r.size <= 0), key=lambda r: r.uid)
        size = max(1, min(int(batch_size), 500))
        for start in range(0, len(rows), size):
            yield rows[start:start + size]

    async def film_files(self, fid: str) -> list[FileRec]:
        return [r for r in self.files.values() if r.film == fid]

    async def rebind_recovered(self, refs, recovery_channels):
        """Only exact Telegram identities from explicitly trusted channels.
        Preserve catalogue identity, counts, and metadata; never create a row."""
        result = {}
        for uid,ch,mid,file_id in refs:
            if ch not in recovery_channels or not file_id:continue
            r=self.files.get(uid)
            if not r:continue
            result[uid]=r.film
            if r.ch == ch and r.mid > mid:continue
            r.ch,r.mid,r.tg_file_id,r.source_state=ch,mid,file_id,"verified"
        return result

    async def mark_source(self,rec,state):
        r=self.files.get(rec.uid)
        if r and (r.ch,r.mid)==(rec.ch,rec.mid):r.source_state=state

    async def remember_media_id(self, uid: str, file_id: str) -> None:
        if file_id and uid in self.files:self.files[uid].tg_file_id=file_id

    async def get_file(self, uid: str) -> FileRec | None:
        return self.files.get(uid)

    async def remove_file(self, uid: str) -> FileRec | None:
        r = self.files.pop(uid, None)
        if r and r.film in self.films:
            self.films[r.film]["n"] -= 1
        return r

    async def lookalikes(self, limit: int = DEDUPE_BATCH) -> list[dict]:
        """Extra copies of the same film + exact size (the first one found is the copy to keep)."""
        first: dict[tuple, str] = {}
        out = []
        for r in sorted(self.files.values(), key=lambda r: (r.film, r.size, r.uid)):
            if not r.size:
                continue
            key = dupe_key(r.film, r.size, r.ext, r.langs, r.name, r.uid)
            if key in first:
                if len(out) >= limit:
                    break
                out.append({"uid": r.uid, "film": r.film, "size": r.size, "name": r.name, "ch": r.ch,
                            "mid": r.mid, "keep": first[key]})
            else:
                first[key] = r.uid
        return out

    async def delete_files(self, items: list[dict], kind: str = "lookalike") -> int:
        await self.note_skips([{"kind": kind, "uid": i["uid"], "name": i["name"], "ch": i["ch"], "mid": i["mid"],
                                "size": i["size"], "keep": i.get("keep")} for i in items])
        n = 0
        for i in items:
            if await self.remove_file(i["uid"]):
                n += 1
        return n

    async def iter_file_names(self) -> AsyncIterator[dict]:
        for r in list(self.files.values()):
            if r.name:
                yield {"uid": r.uid, "film": r.film, "name": r.name, "ch": r.ch, "mid": r.mid, "size": r.size}

    async def iter_file_batches(self, batch_size: int = 500) -> AsyncIterator[list[FileRec]]:
        rows = sorted((r for r in self.files.values() if r.name or r.caption), key=lambda r: r.uid)
        size = max(1, min(int(batch_size), 1000))
        for start in range(0, len(rows), size):
            yield rows[start:start + size]

    async def bulk_reparse_files(self, records: list[FileRec], film_meta: dict[str, tuple[str, int | None]] | None = None) -> int:
        records = [rec for rec in records if not self.films.get(getattr(self.files.get(rec.uid), "film", None), {}).get("locked")]
        for rec in records:
            self.files[rec.uid] = rec
        if film_meta:
            for fid, (title, year) in film_meta.items():
                d = self.films.setdefault(fid, {"t": title, "y": year, "n": 0, "h": 0, "a": [], "ts": self._clock + 1})
                if not d.get("locked"):
                    d["t"], d["y"] = title, year
        return len(records)

    async def bulk_remove_files(self, uids: list[str]) -> int:
        removed = 0
        for uid in uids:
            if self.files.pop(uid, None) is not None:
                removed += 1
        return removed

    async def rebuild_films(self, film_meta: dict[str, tuple[str, int | None]] | None = None) -> dict:
        meta = film_meta or {}
        counts: dict[str, int] = {}
        for rec in self.files.values():
            counts[rec.film] = counts.get(rec.film, 0) + 1
        removed = sum(1 for fid in self.films if fid not in counts and not self.films[fid].get("locked"))
        rebuilt: dict[str, dict] = {fid:dict(d,n=0) for fid,d in self.films.items() if d.get("locked") and fid not in counts}
        for fid, n in counts.items():
            base = dict(self.films.get(fid, {"t": fid, "y": None, "h": 0, "a": [], "ts": self._clock + 1}))
            if fid in meta and not base.get("locked"):
                base["t"], base["y"] = meta[fid]
            base["n"] = n
            rebuilt[fid] = base
        self.films = rebuilt
        return {"films": len(counts), "removed_empty": removed}

    async def reparse_file(self, rec: FileRec, title: str, year: int | None) -> str | None:
        """Insert or refresh one file after parsing; return its previous film id."""
        old = self.files.get(rec.uid)
        previous = old.film if old else None
        if previous and self.films.get(previous, {}).get("locked"):
            return previous
        if not old:
            await self.add_files([rec], {rec.film:(title,year)})
            return None
        if previous != rec.film:
            if previous in self.films:
                self.films[previous]["n"] = max(0, self.films[previous]["n"] - 1)
            d = self.films.setdefault(rec.film, {"t": title, "y": year, "n": 0, "h": 0, "a": [], "ts": self._clock + 1})
            d["n"] += 1
        self.files[rec.uid] = rec
        d = self.films.setdefault(rec.film, {"t": title, "y": year, "n": 0, "h": 0, "a": [], "ts": self._clock + 1})
        if not d.get("locked"):
            d["t"], d["y"] = title, year
        if previous and previous != rec.film and previous in self.films and self.films[previous]["n"] <= 0:
            self.films.pop(previous, None)
        return previous

    async def remove_film_if_empty(self, fid: str) -> bool:
        if any(r.film == fid for r in self.files.values()):
            return False
        if self.films.get(fid,{}).get("locked"):
            self.films[fid]["n"] = 0
            return False
        return self.films.pop(fid, None) is not None

    async def files_by_uid(self, uids: list[str]) -> dict[str, FileRec]:
        return {u: self.files[u] for u in uids if u in self.files}

    async def bump_hit(self, fid: str) -> None:
        if fid in self.films:
            self.films[fid]["h"] += 1
        k = (_today(), fid)
        self.daily[k] = self.daily.get(k, 0) + 1

    async def add_hit_counts(self, deltas):
        for (day,fid),n in deltas.items():
            if fid in self.films:
                self.films[fid]["h"] += n
            self.daily[(day,fid)] = self.daily.get((day,fid),0)+n

    async def top_films(self, days: int = 7, limit: int = 30) -> list[tuple[str, int]]:
        since = (date.today() - timedelta(days=days)).isoformat()
        agg: dict[str, int] = {}
        for (d, f), n in self.daily.items():
            if d >= since:
                agg[f] = agg.get(f, 0) + n
        return sorted(agg.items(), key=lambda x: -x[1])[:limit]

    async def recent_films(self, limit: int = 30) -> list[str]:
        rows = sorted(((d["ts"], f) for f, d in self.films.items()), reverse=True)
        return [f for _, f in rows[:limit]]

    async def prune_daily(self, keep_days: int = 30) -> None:
        cut = (date.today() - timedelta(days=keep_days)).isoformat()
        self.daily = {k: v for k, v in self.daily.items() if k[0] >= cut}

    async def add_alias(self, fid: str, alias: str) -> None:
        if fid in self.films and alias not in self.films[fid]["a"]:
            self.films[fid]["a"].append(alias)

    async def settings(self) -> dict:
        return {**DEFAULTS, **self.cfg}

    async def set_setting(self, key: str, value) -> None:
        self.cfg[key] = value

    async def touch_user(self, uid: int, day: str) -> tuple[bool, bool]:
        """(first time we've ever seen them, first time today). One cheap write per person per day."""
        new = uid not in self.users
        u = self.users.setdefault(uid, {})
        first_today = new or u.get("ls") != day
        prior = u.get("ls")
        u["ad"] = sorted(set(u.get("ad", [])) | ({prior} if isinstance(prior,str) else set()) | {day})[:14]
        u["ls"] = day
        return new, first_today

    async def claim_invite(self, uid, kind, day):
        u=self.users.get(uid,{})
        if kind=="survey":
            if len(u.get("ad",[]))<3 or u.get("sv") or u.get("survey_invited"):return False
        elif kind=="game":
            if len(u.get("ad",[]))<14 or u.get("game_invited") or u.get("survey_invited")==day:return False
        else:return False
        u[kind+"_invited"]=day
        return True

    async def get_user(self, uid: int) -> dict:
        return dict(self.users.get(uid, {}))

    async def set_compact_cards(self,uid: int,value: bool):
        self.users.setdefault(uid,{})["compact_cards"]=bool(value)

    async def set_watchlist(self, uid: int, ids: list[str]) -> None:
        self.users.setdefault(uid, {})["wl"] = list(ids)

    async def add_search_counts(self, deltas: dict[int, int]) -> None:
        for uid, n in deltas.items():
            u = self.users.setdefault(uid, {})
            u["sc"] = u.get("sc", 0) + n

    async def record_stars_payment(self, payment_id: str, uid: int, stars: int, day: str) -> bool:
        """Record a Telegram payment exactly once by Telegram's charge ID."""
        if not payment_id or payment_id in self.stars_payments:
            return False
        self.stars_payments[payment_id] = {"uid": uid, "stars": stars, "day": day}
        await self.stats_add(day, {"stars": stars, "payments": 1})
        return True

    async def stats_add(self, day: str, deltas: dict) -> None:
        d = self.daily_stats.setdefault(day, {})
        for k, v in deltas.items():
            d[k] = d.get(k, 0) + v

    async def stats_get(self, day: str) -> dict:
        return dict(self.daily_stats.get(day, {}))

    async def user_requests(self, uid: int) -> list[dict]:
        return [{"key": k, "text": d["t"]} for k, d in self.reqs.items() if d["open"] and uid in d["u"]]

    async def cancel_request(self, key: str, uid: int) -> None:
        d = self.reqs.get(key)
        if d and uid in d["u"]:
            d["u"].remove(uid)
            if uid in d.get("notified", []):
                d["notified"].remove(uid)
            if not d["u"]:
                d["open"] = False

    async def banned_ids(self) -> set[int]:
        return {u for u, d in self.users.items() if d.get("b")}

    async def set_banned(self, uid: int, flag: bool) -> None:
        self.users.setdefault(uid, {})["b"] = flag

    async def add_request(self, qkey: str, text: str, uid: int) -> tuple[int, bool, bool]:
        """(people asking, is this a brand-new request, did this person just add themselves)"""
        d = self.reqs.get(qkey)
        if d is None or not d["open"]:
            self.reqs[qkey] = {"t": text, "u": [uid], "open": True, "ts": time.time_ns(), "notified": []}
            return 1, True, True
        added = uid not in d["u"]
        if added:
            d["u"].append(uid)
        return len(d["u"]), False, added

    async def open_requests(self, limit: int = 50) -> list[dict]:
        rows = [{"key": k, "text": d["t"], "users": list(d["u"]),
                 "ts": d.get("ts"), "notified": list(d.get("notified", []))}
                for k, d in self.reqs.items() if d["open"]]
        return sorted(rows, key=lambda r: -len(r["users"]))[:limit]

    async def record_request_notice(self, req: dict, uid: int) -> bool:
        d = self.reqs.get(req["key"])
        if not d or not d["open"] or d.get("ts") != req.get("ts") or d["t"] != req["text"] or uid not in d["u"]:
            return False
        notices = d.setdefault("notified", [])
        if uid not in notices:
            notices.append(uid)
        return True

    async def close_notified_request(self, req: dict) -> bool:
        d = self.reqs.get(req["key"])
        if not d or not d["open"] or d.get("ts") != req.get("ts") or d["t"] != req["text"]:
            return False
        if not set(d["u"]) <= set(d.get("notified", [])):
            return False
        d["open"] = False
        return True

    async def scan_open_requests(self, after: str | None = None, limit: int = 100) -> list[dict]:
        keys = sorted(k for k,d in self.reqs.items() if d["open"] and (after is None or k>after))[:limit]
        return [{"key":k,"text":self.reqs[k]["t"],"users":list(self.reqs[k]["u"]),
                 "ts":self.reqs[k].get("ts"),"notified":list(self.reqs[k].get("notified",[]))} for k in keys]

    async def resolve_open_request(self, req, reason, body, buttons):
        d = self.reqs.get(req["key"])
        if not d or not d["open"] or d.get("ts") != req.get("ts") or d["t"] != req["text"]:
            return False
        d.update(open=False, resolution=reason, notice_pending=bool(body), notice_body=body,
                 notice_buttons=buttons, notice_failed=[])
        return True

    async def pending_request_notices(self, limit=500):
        return [{"key":k,"ts":d.get("ts"),"users":list(d["u"]),
                 "notified":list(d.get("notified",[])),"failed":list(d.get("notice_failed",[])),
                 "body":d["notice_body"],"buttons":d["notice_buttons"]}
                for k,d in self.reqs.items() if not d["open"] and d.get("notice_pending")][:limit]

    async def record_resolution_notice(self, req, uid, failed=False):
        d = self.reqs.get(req["key"])
        if not d or d["open"] or d.get("ts") != req.get("ts") or not d.get("notice_pending"):
            return False
        done = d.setdefault("notice_failed" if failed else "notified", [])
        if uid not in done:done.append(uid)
        return True

    async def finish_resolution_notices(self, req):
        d = self.reqs.get(req["key"])
        if not d or d["open"] or d.get("ts") != req.get("ts") or not d.get("notice_pending"):
            return False
        if set(d["u"]) <= (set(d.get("notified",[])) | set(d.get("notice_failed",[]))):
            d["notice_pending"]=False
            return True
        return False

    async def close_request(self, qkey: str) -> None:
        if qkey in self.reqs:
            self.reqs[qkey]["open"] = False

    async def get_request(self, qkey: str) -> dict | None:
        d = self.reqs.get(qkey)
        return {"key": qkey, "text": d["t"], "users": list(d["u"]), "open": d["open"],
                "ts": d.get("ts"), "notified": list(d.get("notified", []))} if d else None

    async def delete_request(self, qkey: str) -> bool:
        return bool(self.reqs.pop(qkey, None))

    async def add_miss(self, qkey: str, uid: int | None = None) -> None:
        d = self.miss.setdefault(qkey, {"n": 0, "u": []})
        d["n"] += 1
        if uid and uid > 0 and uid not in d["u"]:
            d["u"].append(uid)

    async def top_misses(self, limit: int = 15) -> list[tuple[str, int]]:
        return sorted(((k, d["n"]) for k, d in self.miss.items()), key=lambda x: -x[1])[:limit]

    async def digest_candidates(self, since_ts: float, until_ts: float, min_year: int = 2026) -> list[dict]:
        out = []
        for fid, d in self.films.items():
            y = d.get("y")
            ts = float(d.get("ts") or 0)
            if y is not None and int(y) >= min_year and int(d.get("n") or 0) > 0 and since_ts < ts <= until_ts:
                out.append({"fid": fid, "title": d["t"], "year": int(y), "ts": ts, "aliases": list(d.get("a", []))})
        return out

    async def digest_window_films(self, since_ts: float, until_ts: float, limit: int = 500) -> list[dict]:
        out = []
        for fid, d in self.films.items():
            ts = float(d.get("ts") or 0)
            if int(d.get("n") or 0) > 0 and since_ts < ts <= until_ts:
                y = d.get("y")
                out.append({"fid": fid, "title": d["t"], "year": int(y) if y is not None else None,
                            "ts": ts, "aliases": list(d.get("a", []))})
        out.sort(key=lambda x: (-x["ts"], x["fid"]))
        return out[:limit]

    async def get_films_by_ids(self, fids: list[str], *, include_hidden=False) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for fid in fids:
            d = self.films.get(fid)
            if d and int(d.get("n") or 0) > 0:
                y = d.get("y")
                out[fid] = {"fid": fid, "title": d["t"], "year": int(y) if y is not None else None,
                            "ts": float(d.get("ts") or 0), "aliases": list(d.get("a", []))}
        return out

    async def demand_records(self) -> tuple[list[dict], list[dict]]:
        reqs = [{"key": k, "text": d["t"], "users": list(d.get("u") or ())} for k, d in self.reqs.items()]
        misses = [{"key": k, "text": k, "users": list(d.get("u") or ())} for k, d in self.miss.items() if d.get("u")]
        return reqs, misses

    async def schedule_delete(self, chat: int, mid: int, at: float) -> None:
        self.dels.append({"c": chat, "m": mid, "at": at})

    async def due_deletes(self, now: float, limit: int = 100) -> list[tuple[object, int, int]]:
        return [(d, d["c"], d["m"]) for d in self.dels if d["at"] <= now][:limit]

    async def clear_deletes(self, keys: list) -> None:
        self.dels = [d for d in self.dels if not any(d is k for k in keys)]

    async def add_report(self, uid: str, code: str, user: int) -> tuple[int, dict, bool]:
        """(distinct reporters, reason counts, was this reporter new?)"""
        d = self.reports.setdefault(uid, {"u": [], "c": {}})
        new = user not in d["u"]
        if new:
            d["u"].append(user)
            d["c"][code] = d["c"].get(code, 0) + 1
        return len(d["u"]), dict(d["c"]), new

    async def clear_reports(self, uid: str) -> None:
        self.reports.pop(uid, None)

    async def note_skips(self, items: list[dict]) -> None:
        for i in items:
            self._clock += 1
            self.skipped[i["uid"]] = {"k": i["kind"], "n": (i.get("name") or "")[:100], "c": i["ch"], "m": i["mid"],
                                      "z": i.get("size", 0), "keep": i.get("keep"), "t": self._clock}

    async def clear_skips(self, uids: list[str]) -> None:
        for u in uids:
            self.skipped.pop(u, None)

    async def skip_counts(self) -> dict[str, int]:
        return {k: sum(1 for d in self.skipped.values() if d["k"] == k) for k in SKIP_KINDS}

    def _skip_rows(self, kind: str) -> list[dict]:
        rows = sorted(((d["t"], u, d) for u, d in self.skipped.items() if d["k"] == kind), reverse=True)
        return [{"uid": u, "n": d["n"], "c": d["c"], "m": d["m"], "z": d["z"], "keep": d["keep"]} for _, u, d in rows]

    async def skips_page(self, kind: str, page: int, size: int = 10) -> tuple[int, list[dict]]:
        rows = self._skip_rows(kind)
        return len(rows), rows[page * size:(page + 1) * size]

    async def skips_all(self, kind: str) -> list[dict]:
        return self._skip_rows(kind)[:SKIP_CAP]

    async def prune_skips(self, cap: int = SKIP_CAP) -> None:
        for kind in SKIP_KINDS:
            rows = self._skip_rows(kind)
            for r in rows[cap:]:
                self.skipped.pop(r["uid"], None)

    async def donor_add(self, uid: int, days: int = 90, name: str = "") -> str:
        u = self.users.setdefault(uid, {})
        curr = u.get("su")
        try:
            base = date.fromisoformat(curr) if curr and curr >= _today() else date.today()
        except ValueError:
            base = date.today()
        new_date = (base + timedelta(days=days)).isoformat()
        u["su"] = new_date
        if name:
            u["name"] = name
        return new_date

    async def donor_set_join_bypass(self, uid: int, expiry: str) -> None:
        self.users.setdefault(uid, {})["jb"] = expiry

    async def donor_set_clean_files(self, uid: int, expiry: str) -> None:
        self.users.setdefault(uid, {})["cf"] = expiry

    async def donor_remove(self, uid: int) -> bool:
        u = self.users.get(uid)
        if u and u.get("su"):
            u["su"] = None
            return True
        return False

    async def donor_list(self) -> list[dict]:
        today = _today()
        out = []
        for uid, u in self.users.items():
            if u.get("su") and u["su"] >= today:
                out.append({"uid": uid, "su": u["su"], "name": u.get("name", ""), "wall": bool(u.get("wall"))})
        return sorted(out, key=lambda x: x["su"])

    async def set_wall_name(self, uid: int, name: str) -> None:
        self.users.setdefault(uid, {})["wall_name"] = name[:60]

    async def set_wall_opt_in(self, uid: int, flag: bool) -> None:
        self.users.setdefault(uid, {})["wall"] = flag

    async def get_supporters_wall(self) -> list[str]:
        today = _today()
        out = []
        for uid, u in self.users.items():
            if u.get("su") and u["su"] >= today and u.get("wall"):
                out.append(_wall_display_name(u, uid))
        return out

    async def record_survey(self, uid: int, answers: dict) -> None:
        u = self.users.setdefault(uid, {})
        u["sv"] = True
        for q, ans in answers.items():
            d = self.survey_totals.setdefault(q, {})
            d[ans] = d.get(ans, 0) + 1
        d_tot = self.survey_totals.setdefault("_meta", {})
        d_tot["count"] = d_tot.get("count", 0) + 1
        g, a, c = answers.get("gender"), answers.get("age"), answers.get("country")
        if c and g and a:
            cohorts = self.survey_totals.setdefault("_cohorts", {})
            cohort_key = f"{c} • {g} • {a}"
            cohorts[cohort_key] = cohorts.get(cohort_key, 0) + 1

    async def get_survey_stats(self) -> dict:
        return self.survey_totals

    async def add_claim(self, uid: int, name: str, method: str, note: str = "") -> tuple[bool, str]:
        now = time.time()
        for cid, c in getattr(self, "claims", {}).items():
            if c["uid"] != uid:
                continue
            if c["status"] == "pending":
                return False, cid
            if c["status"] == "declined" and now - c.get("resolved_at", 0) < 86400:
                return False, cid
        if not hasattr(self, "claims"):
            self.claims = {}
        cid = f"cl_{len(self.claims) + 1}"
        self.claims[cid] = {"id": cid, "uid": uid, "name": name, "method": method, "note": note,
                            "status": "pending", "receipt_submitted": False, "date": _today()}
        return True, cid

    async def list_pending_claims(self, limit: int = 20) -> list[dict]:
        return [dict(c) for c in getattr(self, "claims", {}).values() if c.get("status") == "pending"][:max(1, min(limit, 100))]

    async def pending_claim_for_receipt(self, uid: int) -> dict | None:
        for c in getattr(self, "claims", {}).values():
            if c.get("uid") == uid and c.get("status") == "pending":
                return c
        return None

    async def submit_claim_receipt(self, cid: str, note: str = "") -> bool:
        c = await self.get_claim(cid)
        if not c or c.get("status") != "pending" or c.get("receipt_submitted"):
            return False
        c["note"] = note
        c["receipt_submitted"] = True
        return True

    async def reset_claim_receipt(self, cid: str) -> None:
        c = await self.get_claim(cid)
        if c and c.get("status") == "pending":
            c["receipt_submitted"] = False

    async def get_claim(self, cid: str) -> dict | None:
        return getattr(self, "claims", {}).get(cid)

    async def resolve_claim(self, cid: str, status: str) -> bool:
        c = await self.get_claim(cid)
        if c:
            c["status"] = status
            c["resolved_at"] = time.time()
            return True
        return False

    async def existing_lookalike(self, rec):
        if not rec.size:
            return None
        key = dupe_key(rec.film,rec.size,rec.ext,rec.langs,rec.name,rec.uid)
        return next((r.uid for r in self.files.values() if r.uid != rec.uid and r.size and dupe_key(r.film,r.size,r.ext,r.langs,r.name,r.uid)==key),None)

    async def seen_file_ids(self, uids):
        return set(uids) & (self.files.keys() | self.skipped.keys())

    async def latest_indexed_id(self, ch):
        return max((r.mid for r in self.files.values() if r.ch == ch), default=0)

    async def iter_title_locks(self):
        for fid, d in self.films.items():
            if d.get('locked'):
                yield {'fid': fid, 'title': d['t'], 'year': d.get('y')}

    async def set_title_lock(self, fid, title, year, locked):
        d = self.films[fid]
        d.update(t=title, y=year, locked=locked)

    async def storage_report(self):
        return 'Memory store: no Atlas storage measurement.'

    async def counts(self) -> dict:
        today = _today()
        return {"files": len(self.files), "films": len(self.films), "users": len(self.users),
                "requests": sum(1 for d in self.reqs.values() if d["open"]),
                "supporters": sum(1 for u in self.users.values() if u.get("su") and u["su"] >= today),
                "db_mb": None}


class MongoStore:
    """Atlas-backed store. Needs pymongo >= 4.9 (async client)."""

    def __init__(self, uri: str, db_name: str) -> None:
        from pymongo import AsyncMongoClient
        self.db = AsyncMongoClient(uri, serverSelectionTimeoutMS=20000)[db_name]

    @property
    def cfg(self) -> dict:
        return {}

    async def setup(self) -> None:
        await self.db.files.create_index([("f", 1), ("z", 1)])      # film lookup + same-size check
        try:
            await self.db.files.drop_index("f_1")                    # the compound index covers it
        except Exception:
            pass
        await self.db.files.create_index([("c", 1), ("m", 1)])
        await self.db.requests.create_index("open")
        await self.db.requests.create_index("u")
        await self.db.daily.create_index("d")
        await self.db.films.create_index("ts")
        await self.db.films.create_index([("y", 1), ("ts", 1)])
        await self.db.deletions.create_index("at")
        await self.db.skips.create_index([("k", 1), ("t", -1)])

    async def ping(self) -> bool:
        try:
            await self.db.command("ping")
            return True
        except Exception:
            return False

    async def iter_films(self) -> AsyncIterator[dict]:
        async for d in self.db.films.find({}, batch_size=5000):
            yield {"fid": d["_id"], "title": d["t"], "year": d.get("y"), "n": d.get("n", 0),
                   "hits": d.get("h", 0), "aliases": d.get("a", [])}

    async def add_files(self, recs: list[FileRec], films: dict[str, tuple], recovery_channels=()) -> tuple[list[FileRec], int, list]:
        """(newly added, how many we already had, [(look-alike record, uid of the copy we kept)])"""
        from pymongo import UpdateOne
        if not recs:
            return [], 0, []
        known = {d["_id"] async for d in self.db.files.find({"_id": {"$in": [r.uid for r in recs]}}, {"_id": 1})}
        # Coalesce identical Telegram IDs before constructing upserts.
        fresh = list({r.uid:r for r in recs if r.uid not in known}.values())
        existing: dict[tuple, str] = {}
        sized = [r for r in fresh if r.size]
        if sized:
            async for d in self.db.files.find({"f": {"$in": list({r.film for r in sized})},
                                               "z": {"$in": list({r.size for r in sized})}},
                                              {"f": 1, "z": 1, "x": 1, "l": 1, "n": 1}):
                existing.setdefault(dupe_key(d["f"], d["z"], d.get("x"), d.get("l", ()), d.get("n", ""), d["_id"]), d["_id"])
        new, look, seen = [], [], {}
        for r in fresh:
            key = dupe_key(r.film, r.size, r.ext, r.langs, r.name, r.uid)
            if r.size and (key in existing or key in seen) and not (r.ch in recovery_channels and r.tg_file_id):
                look.append((r, existing.get(key) or seen[key]))    # same film, same byte size: a re-upload
                continue
            if r.size:
                seen[key] = r.uid
            new.append(r)
        ops = [UpdateOne({"_id": r.uid}, {"$setOnInsert": _doc(r)}, upsert=True) for r in new]
        ops += [UpdateOne({"_id": r.uid}, {"$set": _meta(r)}) for r in recs if r.uid in known]   # refresh details
        added: list[FileRec] = []
        if ops:
            res = await self.db.files.bulk_write(ops, ordered=False)
            added = [new[i] for i in sorted(res.upserted_ids)]
        per_film: dict[str, int] = {}
        for r in added:
            per_film[r.film] = per_film.get(r.film, 0) + 1
        if per_film:
            now = int(time.time())
            await self.db.films.bulk_write([
                UpdateOne({"_id": f}, {"$setOnInsert": {"t": films[f][0], "y": films[f][1], "h": 0, "a": [], "ts": now},
                                       "$inc": {"n": n}}, upsert=True)
                for f, n in per_film.items()], ordered=False)
        return added, len(known), look

    async def film_files(self, fid: str) -> list[FileRec]:
        return [_rec(d) async for d in self.db.files.find({"f": fid})]

    async def rebind_recovered(self, refs, recovery_channels):
        """Exact-match recovery only; old source retained for audit, no upsert."""
        from pymongo import UpdateOne
        refs={uid:(ch,mid,file_id) for uid,ch,mid,file_id in refs if ch in recovery_channels and file_id}
        if not refs:return {}
        result={}
        ops=[]
        async for row in self.db.files.find({"_id":{"$in":list(refs)}},{"_id":1,"f":1,"c":1,"m":1,"source_before_recovery":1}):
            uid=row["_id"];ch,mid,file_id=refs[uid]
            result[uid]=row["f"]
            # Do not let a historical replay move a pointer backwards in the same channel.
            if row["c"] == ch and row["m"] > mid:continue
            values={"c":ch,"m":mid,"tg_file_id":file_id,"source_state":"verified"}
            if (row["c"],row["m"])!=(ch,mid) and "source_before_recovery" not in row:
                values["source_before_recovery"]={"c":row["c"],"m":row["m"]}
            ops.append(UpdateOne({"_id":uid,"c":row["c"],"m":row["m"]},{"$set":values}))
        if ops:await self.db.files.bulk_write(ops,ordered=False)
        return result

    async def mark_source(self,rec,state):
        await self.db.files.update_one({"_id":rec.uid,"c":rec.ch,"m":rec.mid},{"$set":{"source_state":state}})

    async def remember_media_id(self, uid: str, file_id: str) -> None:
        if file_id:
            await self.db.files.update_one({"_id":uid},{"$set":{"tg_file_id":file_id}})

    async def get_file(self, uid: str) -> FileRec | None:
        d = await self.db.files.find_one({"_id": uid})
        return _rec(d) if d else None

    async def get_film(self, fid: str) -> dict | None:
        d = await self.db.films.find_one({"_id": fid})
        return {"fid": d["_id"], "title": d["t"], "year": d.get("y"), "n": d.get("n", 0),
                "hits": d.get("h", 0), "aliases": list(d.get("a", [])), "ts": d.get("ts", 0)} if d else None

    async def update_file_size(self, uid: str, size: int) -> None:
        if size > 0:
            await self.db.files.update_one({"_id": uid}, {"$set": {"z": int(size)}})

    async def bulk_update_sizes(self, sizes: dict[str, int]) -> int:
        from pymongo import UpdateOne
        ops = [UpdateOne({"_id": uid}, {"$set": {"z": int(sz)}}) for uid, sz in sizes.items() if sz > 0]
        if not ops:
            return 0
        updated = 0
        for start in range(0, len(ops), 500):
            res = await self.db.files.bulk_write(ops[start:start + 500], ordered=False)
            updated += int(getattr(res, "modified_count", 0) or 0)
        return updated

    async def iter_zero_size_files(self, batch_size: int = 200) -> AsyncIterator[list[FileRec]]:
        """Keyset-paginated scan yielding records whose byte size z is missing or 0."""
        size = max(1, min(int(batch_size), 500))
        last = None
        proj = {"f": 1, "c": 1, "m": 1, "z": 1, "r": 1, "s": 1, "l": 1, "n": 1, "k": 1, "g": 1, "t": 1, "x": 1, "cap": 1}
        while True:
            filt: dict = {"$or": [{"z": {"$lte": 0}}, {"z": {"$exists": False}}]}
            if last is not None:
                filt["_id"] = {"$gt": last}
            docs = await self.db.files.find(filt, proj).sort("_id", 1).limit(size).to_list(length=size)
            if not docs:
                break
            yield [_rec(d) for d in docs]
            last = docs[-1]["_id"]
            if len(docs) < size:
                break

    async def remove_file(self, uid: str) -> FileRec | None:
        d = await self.db.files.find_one_and_delete({"_id": uid})
        if not d:
            return None
        await self.db.films.update_one({"_id": d["f"]}, {"$inc": {"n": -1}})
        return _rec(d)

    async def lookalikes(self, limit: int = DEDUPE_BATCH) -> list[dict]:
        """Extra copies of the same film + exact size, up to `limit` per round. Streams the collection
        in index order and only holds one (film, size) group at a time, so memory stays small."""
        out: list[dict] = []
        group: list[dict] = []
        gkey = None

        def flush() -> None:
            first: dict[tuple, str] = {}
            for d in group:
                k = dupe_key(d["f"], d["z"], d.get("x"), d.get("l", ()), d.get("n", ""), d["_id"])
                if k in first:
                    out.append({"uid": d["_id"], "film": d["f"], "size": d["z"], "name": d.get("n", ""),
                                "ch": d.get("c", 0), "mid": d.get("m", 0), "keep": first[k]})
                else:
                    first[k] = d["_id"]
        cur = self.db.files.find({"z": {"$gt": 0}}, {"f": 1, "z": 1, "n": 1, "c": 1, "m": 1, "x": 1, "l": 1}) \
            .sort([("f", 1), ("z", 1)])
        async for d in cur:
            key = (d["f"], d["z"])
            if key != gkey:
                flush()
                if len(out) >= limit:
                    return out[:limit]
                group, gkey = [], key
            group.append(d)
        flush()
        return out[:limit]

    async def delete_files(self, items: list[dict], kind: str = "lookalike") -> int:
        from pymongo import UpdateOne
        await self.note_skips([{"kind": kind, "uid": i["uid"], "name": i["name"], "ch": i["ch"], "mid": i["mid"],
                                "size": i["size"], "keep": i.get("keep")} for i in items])
        total, per_film = 0, {}
        for i in range(0, len(items), 1000):
            chunk = items[i:i + 1000]
            res = await self.db.files.delete_many({"_id": {"$in": [x["uid"] for x in chunk]}})
            total += res.deleted_count
            for x in chunk:
                per_film[x["film"]] = per_film.get(x["film"], 0) + 1
        if per_film:
            await self.db.films.bulk_write([UpdateOne({"_id": f}, {"$inc": {"n": -n}}) for f, n in per_film.items()],
                                           ordered=False)
        return total

    async def iter_file_names(self) -> AsyncIterator[dict]:
        async for d in self.db.files.find({"n": {"$nin": ["", None]}}, {"n": 1, "f": 1, "c": 1, "m": 1, "z": 1},
                                          batch_size=2000):
            yield {"uid": d["_id"], "film": d["f"], "name": d["n"], "ch": d.get("c", 0), "mid": d.get("m", 0),
                   "size": d.get("z", 0)}

    async def iter_file_batches(self, batch_size: int = 500) -> AsyncIterator[list[FileRec]]:
        """Read file records in bounded keyset pages over _id (no unindexed filter or long cursor)."""
        size = max(1, min(int(batch_size), 1000))
        last = None
        proj = {"f": 1, "c": 1, "m": 1, "z": 1, "r": 1, "s": 1, "l": 1, "n": 1, "k": 1, "g": 1, "t": 1, "x": 1, "cap": 1}
        while True:
            filt = {"_id": {"$gt": last}} if last is not None else {}
            docs = await self.db.files.find(filt, proj).sort("_id", 1).limit(size).to_list(length=size)
            if not docs:
                break
            batch = [_rec(doc) for doc in docs if doc.get("n") or doc.get("cap")]
            if batch:
                yield batch
            last = docs[-1]["_id"]
            if len(docs) < size:
                break

    async def bulk_reparse_files(self, records: list[FileRec], film_meta: dict[str, tuple[str, int | None]] | None = None) -> int:
        """Update only parsed metadata in bulk (never clobber byte size z or post location c/m)."""
        from pymongo import UpdateOne
        if records:
            old_films = {d["_id"]: d["f"] async for d in self.db.files.find({"_id": {"$in": [r.uid for r in records]}}, {"f":1})}
            locks = {d["_id"] async for d in self.db.films.find({"_id": {"$in": list(set(old_films.values()))}, "locked": True}, {"_id":1})}
            records = [r for r in records if old_films.get(r.uid) not in locks]
        if records:
            ops = [UpdateOne({"_id": rec.uid}, {"$set": {
                "f": rec.film, "r": rec.res, "s": rec.src, "l": list(rec.langs),
                "n": rec.name, "k": rec.codec, "g": rec.grp, "t": list(rec.tags), "x": rec.ext, **({"cap":rec.caption[:512]} if rec.caption else {}),
            }}) for rec in records]
            await self.db.files.bulk_write(ops, ordered=False)
        if film_meta:
            locked = {d["_id"] async for d in self.db.films.find({"_id":{"$in":list(film_meta)}, "locked":True}, {"_id":1})}
            film_meta = {k:v for k,v in film_meta.items() if k not in locked}
        if film_meta:
            now = int(time.time())
            ops = [UpdateOne({"_id": fid}, {"$set": {"t": title, "y": year},
                              "$setOnInsert": {"h": 0, "a": [], "ts": now}}, upsert=True)
                   for fid, (title, year) in film_meta.items()]
            await self.db.films.bulk_write(ops, ordered=False)
        return len(records)

    async def bulk_remove_files(self, uids: list[str]) -> int:
        """Delete file records in bounded chunks; film counts are reconciled afterwards by rebuild_films."""
        removed = 0
        for start in range(0, len(uids), 500):
            res = await self.db.files.delete_many({"_id": {"$in": uids[start:start + 500]}})
            removed += int(getattr(res, "deleted_count", 0) or 0)
        return removed

    async def rebuild_films(self, film_meta: dict[str, tuple[str, int | None]] | None = None) -> dict:
        """Reconcile film counts and metadata once from files, deleting all zero-file films immediately."""
        from pymongo import UpdateOne
        meta = dict(film_meta or {})
        if meta:
            async for d in self.db.films.find({"locked": True}, {"_id":1}):
                meta.pop(d["_id"], None)
        cur = await self.db.files.aggregate([{"$group": {"_id": "$f", "n": {"$sum": 1}}}], allowDiskUse=True)
        active = []
        ops = []
        now = int(time.time())
        async for row in cur:
            fid, count = row["_id"], int(row["n"])
            active.append(fid)
            set_fields: dict = {"n": count}
            if fid in meta:
                title, year = meta[fid]
                set_fields["t"] = title
                set_fields["y"] = year
                set_on_ins = {"h": 0, "a": [], "ts": now}
            else:
                set_on_ins = {"t": fid, "y": None, "h": 0, "a": [], "ts": now}
            ops.append(UpdateOne({"_id": fid}, {"$set": set_fields, "$setOnInsert": set_on_ins}, upsert=True))
            if len(ops) >= 500:
                await self.db.films.bulk_write(ops, ordered=False)
                ops = []
        if ops:
            await self.db.films.bulk_write(ops, ordered=False)
        existing = [d["_id"] async for d in self.db.films.find({}, {"_id":1,"locked":1}) if not d.get("locked")]
        active_set = set(active)
        stale = [fid for fid in existing if fid not in active_set] if existing else []
        if not active_set and existing and await self.db.files.count_documents({}, limit=1) > 0:
            stale = []
        removed = 0
        for start in range(0, len(stale), 500):
            result = await self.db.films.delete_many({"_id": {"$in": stale[start:start + 500]}})
            removed += result.deleted_count
        return {"films": len(active), "removed_empty": removed}

    async def reparse_file(self, rec: FileRec, title: str, year: int | None) -> str | None:
        """Insert or refresh one file and keep film document counts consistent."""
        from pymongo import ReturnDocument
        before = await self.db.files.find_one({"_id":rec.uid}, {"f":1})
        if before and await self.db.films.find_one({"_id":before["f"], "locked":True}, {"_id":1}):
            return before["f"]
        if not before:
            await self.add_files([rec], {rec.film:(title,year)})
            return None
        target_locked = await self.db.films.find_one({"_id":rec.film,"locked":True}, {"_id":1})
        if target_locked:
            target = await self.get_film(rec.film)
            title, year = target["title"], target["year"]
        old = await self.db.files.find_one_and_update({"_id": rec.uid}, {"$set": _doc(rec)},
                                                       return_document=ReturnDocument.BEFORE)
        previous = old.get("f") if old else None
        if old and previous != rec.film:
            await self.db.films.update_one({"_id": previous}, {"$inc": {"n": -1}})
            await self.db.films.update_one({"_id": rec.film},
                {"$set": {"t": title, "y": year}, "$setOnInsert": {"h": 0, "a": [], "ts": int(time.time())}, "$inc": {"n": 1}}, upsert=True)
        elif not old:
            await self.db.films.update_one({"_id": rec.film},
                {"$set": {"t": title, "y": year}, "$setOnInsert": {"h": 0, "a": [], "ts": int(time.time())}, "$inc": {"n": 1}}, upsert=True)
        else:
            await self.db.films.update_one({"_id": rec.film}, {"$set": {"t": title, "y": year}})
        if old and previous and previous != rec.film:
            if not await self.db.files.find_one({"f": previous}, {"_id": 1}):
                await self.db.films.delete_one({"_id": previous})
        return previous

    async def remove_film_if_empty(self, fid: str) -> bool:
        if await self.db.files.find_one({"f": fid}, {"_id": 1}):
            return False
        if await self.db.films.find_one({"_id":fid,"locked":True},{"_id":1}):
            await self.db.films.update_one({"_id":fid},{"$set":{"n":0}})
            return False
        res = await self.db.films.delete_one({"_id": fid})
        return res.deleted_count > 0

    async def files_by_uid(self, uids: list[str]) -> dict[str, FileRec]:
        out: dict[str, FileRec] = {}
        for i in range(0, len(uids), 500):
            async for d in self.db.files.find({"_id": {"$in": uids[i:i + 500]}}):
                out[d["_id"]] = _rec(d)
        return out

    async def bump_hit(self, fid: str) -> None:
        day = _today()
        await self.db.films.update_one({"_id": fid}, {"$inc": {"h": 1}})
        await self.db.daily.update_one({"_id": f"{day}:{fid}"}, {"$inc": {"n": 1}, "$setOnInsert": {"d": day, "f": fid}},
                                       upsert=True)

    async def add_hit_counts(self, deltas):
        from pymongo import UpdateOne
        if not deltas:
            return
        totals = {}
        for (day,fid),n in deltas.items():
            totals[fid] = totals.get(fid,0)+n
        await self.db.films.bulk_write([UpdateOne({"_id":fid},{"$inc":{"h":n}}) for fid,n in totals.items()], ordered=False)
        await self.db.daily.bulk_write([UpdateOne({"_id":f"{day}:{fid}"},{"$inc":{"n":n},"$setOnInsert":{"d":day,"f":fid}},upsert=True) for (day,fid),n in deltas.items()], ordered=False)

    async def top_films(self, days: int = 7, limit: int = 30) -> list[tuple[str, int]]:
        since = (date.today() - timedelta(days=days)).isoformat()
        cur = await self.db.daily.aggregate([{"$match": {"d": {"$gte": since}, "f": {"$nin": self._hidden_ids()}}},
                                             {"$group": {"_id": "$f", "n": {"$sum": "$n"}}},
                                             {"$sort": {"n": -1}}, {"$limit": limit}])
        return [(d["_id"], d["n"]) async for d in cur]

    def _hidden_ids(self):
        return getattr(self, "public_hidden_ids", lambda: [])()

    async def recent_films(self, limit: int = 30) -> list[str]:
        return [d["_id"] async for d in self.db.films.find({"ts": {"$exists": True}, "_id": {"$nin": self._hidden_ids()}}, {"_id": 1})
                .sort("ts", -1).limit(limit)]

    async def prune_daily(self, keep_days: int = 30) -> None:
        await self.db.daily.delete_many({"d": {"$lt": (date.today() - timedelta(days=keep_days)).isoformat()}})

    async def add_alias(self, fid: str, alias: str) -> None:
        await self.db.films.update_one({"_id": fid}, {"$addToSet": {"a": alias}})

    async def settings(self) -> dict:
        return {**DEFAULTS, **(await self.db.settings.find_one({"_id": "main"}) or {})}

    async def set_setting(self, key: str, value) -> None:
        await self.db.settings.update_one({"_id": "main"}, {"$set": {key: value}}, upsert=True)

    async def touch_user(self, uid: int, day: str) -> tuple[bool, bool]:
        """(first time we've ever seen them, first time today). One cheap write per person per day."""
        from pymongo import ReturnDocument
        from pymongo.errors import DuplicateKeyError
        # Keep only 14 verified distinct dates. Seed old accounts from their last recorded use, not account age.
        previous_day={"$cond":[{"$eq":[{"$type":"$ls"},"string"]},["$ls"],[]]}
        history={"$slice":[{"$setUnion":[{"$ifNull":["$ad",[]]},previous_day,[day]]},14]}
        update=[{"$set":{"ls":day,"ad":history,"t":{"$ifNull":["$t",int(time.time())]}}}]
        try:
            old=await self.db.users.find_one_and_update({"_id":uid},update,upsert=True,projection={"ls":1},return_document=ReturnDocument.BEFORE)
        except DuplicateKeyError:
            old=await self.db.users.find_one_and_update({"_id":uid},update,projection={"ls":1},return_document=ReturnDocument.BEFORE)
        return old is None, old is None or old.get("ls")!=day

    async def claim_invite(self,uid,kind,day):
        if kind=="survey":criteria={"ad.2":{"$exists":True},"sv":{"$ne":True},"survey_invited":{"$exists":False}}
        elif kind=="game":criteria={"ad.13":{"$exists":True},"game_invited":{"$exists":False},"survey_invited":{"$ne":day}}
        else:return False
        res=await self.db.users.update_one({"_id":uid,**criteria},{"$set":{kind+"_invited":day}})
        return bool(res.modified_count)

    async def get_user(self, uid: int) -> dict:
        return await self.db.users.find_one({"_id": uid}) or {}

    async def set_compact_cards(self,uid: int,value: bool):
        await self.db.users.update_one({"_id":uid},{"$set":{"compact_cards":bool(value)}},upsert=True)

    async def set_watchlist(self, uid: int, ids: list[str]) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"wl": ids}}, upsert=True)

    async def add_search_counts(self, deltas: dict[int, int]) -> None:
        from pymongo import UpdateOne
        if deltas:
            await self.db.users.bulk_write([UpdateOne({"_id": u}, {"$inc": {"sc": n}}, upsert=True)
                                            for u, n in deltas.items()], ordered=False)

    async def record_stars_payment(self, payment_id: str, uid: int, stars: int, day: str) -> bool:
        """Insert first, relying on Mongo's unique _id to deduplicate redeliveries."""
        if not payment_id:
            return False
        try:
            await self.db.stars_payments.insert_one({"_id": payment_id, "uid": uid, "stars": stars, "day": day, "at": time.time()})
        except Exception as e:
            # Duplicate-key errors mean Telegram redelivered an already recorded payment.
            if "duplicate key" in str(e).lower() or "e11000" in str(e).lower():
                return False
            raise
        await self.stats_add(day, {"stars": stars, "payments": 1})
        return True

    async def stats_add(self, day: str, deltas: dict) -> None:
        if deltas:
            await self.db.stats.update_one({"_id": day}, {"$inc": deltas}, upsert=True)

    async def stats_get(self, day: str) -> dict:
        d = await self.db.stats.find_one({"_id": day}) or {}
        return {k: v for k, v in d.items() if k != "_id"}

    async def user_requests(self, uid: int) -> list[dict]:
        return [{"key": d["_id"], "text": d["t"]} async for d in self.db.requests.find({"u": uid, "open": True})]

    async def cancel_request(self, key: str, uid: int) -> None:
        await self.db.requests.update_one({"_id": key, "open": True}, {"$pull": {"u": uid, "notified": uid}})
        await self.db.requests.update_one({"_id": key, "open": True, "u": []}, {"$set": {"open": False}})

    async def banned_ids(self) -> set[int]:
        return {d["_id"] async for d in self.db.users.find({"b": True}, {"_id": 1})}

    async def set_banned(self, uid: int, flag: bool) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"b": flag}}, upsert=True)

    async def add_request(self, qkey: str, text: str, uid: int) -> tuple[int, bool, bool]:
        """Use conditional updates so a concurrent reconciliation cannot swallow a new requester."""
        from pymongo.errors import DuplicateKeyError
        for _ in range(5):
            d = await self.db.requests.find_one({"_id": qkey})
            if not d or not d.get("open"):
                doc = {"_id": qkey, "t": text, "u": [uid], "open": True,
                       "ts": time.time_ns(), "notified": []}
                if d is None:
                    try:
                        await self.db.requests.insert_one(doc)
                        return 1, True, True
                    except DuplicateKeyError:
                        continue
                result = await self.db.requests.replace_one(
                    {"_id": qkey, "open": {"$ne": True}, "ts": d.get("ts")}, doc)
                if result.matched_count:
                    return 1, True, True
                continue
            result = await self.db.requests.update_one(
                {"_id": qkey, "open": True, "ts": d.get("ts")},
                {"$addToSet": {"u": uid}})
            if result.matched_count:
                return len(d["u"]) + int(bool(result.modified_count)), False, bool(result.modified_count)
        raise RuntimeError("Request changed concurrently; retry")

    async def open_requests(self, limit: int = 50) -> list[dict]:
        rows = [{"key": d["_id"], "text": d["t"], "users": d["u"],
                 "ts": d.get("ts"), "notified": d.get("notified", [])}
                async for d in self.db.requests.find({"open": True}).limit(500)]
        return sorted(rows, key=lambda r: -len(r["users"]))[:limit]

    async def record_request_notice(self, req: dict, uid: int) -> bool:
        result = await self.db.requests.update_one(
            {"_id": req["key"], "open": True, "ts": req.get("ts"), "t": req["text"], "u": uid},
            {"$addToSet": {"notified": uid}})
        return bool(result.matched_count)

    async def close_notified_request(self, req: dict) -> bool:
        # Atomically test the LIVE subscriber set; new subscriptions are not lost.
        result = await self.db.requests.update_one(
            {"_id": req["key"], "open": True, "ts": req.get("ts"), "t": req["text"],
             "$expr": {"$setIsSubset": ["$u", {"$ifNull": ["$notified", []]}]}},
            {"$set": {"open": False}})
        return bool(result.modified_count)

    async def scan_open_requests(self, after: str | None = None, limit: int = 100) -> list[dict]:
        filt={"open":True}
        if after is not None:filt["_id"]={"$gt":after}
        cursor=self.db.requests.find(filt,{"t":1,"u":1,"ts":1,"notified":1}).sort("_id",1).limit(limit)
        return [{"key":d["_id"],"text":d["t"],"users":d["u"],"ts":d.get("ts"),
                 "notified":d.get("notified",[])} async for d in cursor]

    async def resolve_open_request(self, req, reason, body, buttons):
        result = await self.db.requests.update_one(
            {"_id":req["key"],"open":True,"ts":req.get("ts"),"t":req["text"]},
            {"$set":{"open":False,"resolution":reason,"notice_pending":bool(body),
                     "notice_body":body,"notice_buttons":buttons,"notice_failed":[]}})
        return bool(result.modified_count)

    async def pending_request_notices(self, limit=500):
        cursor = self.db.requests.find({"open":False,"notice_pending":True},
            {"u":1,"ts":1,"notified":1,"notice_failed":1,"notice_body":1,"notice_buttons":1}).limit(limit)
        return [{"key":d["_id"],"ts":d.get("ts"),"users":d["u"],
                 "notified":d.get("notified",[]),"failed":d.get("notice_failed",[]),
                 "body":d["notice_body"],"buttons":d["notice_buttons"]} async for d in cursor]

    async def record_resolution_notice(self, req, uid, failed=False):
        result = await self.db.requests.update_one(
            {"_id":req["key"],"open":False,"ts":req.get("ts"),"notice_pending":True,"u":uid},
            {"$addToSet":{"notice_failed" if failed else "notified":uid}})
        return bool(result.matched_count)

    async def finish_resolution_notices(self, req):
        result = await self.db.requests.update_one(
            {"_id":req["key"],"open":False,"ts":req.get("ts"),"notice_pending":True,
             "$expr":{"$setIsSubset":["$u",{"$setUnion":[{"$ifNull":["$notified",[]]},
                                                       {"$ifNull":["$notice_failed",[]]}]}]}},
            {"$set":{"notice_pending":False}})
        return bool(result.modified_count)

    async def close_request(self, qkey: str) -> None:
        await self.db.requests.update_one({"_id": qkey}, {"$set": {"open": False}})

    async def get_request(self, qkey: str) -> dict | None:
        d = await self.db.requests.find_one({"_id": qkey})
        return {"key": d["_id"], "text": d["t"], "users": d.get("u", []), "open": d.get("open", False),
                "ts": d.get("ts"), "notified": d.get("notified", [])} if d else None

    async def delete_request(self, qkey: str) -> bool:
        res = await self.db.requests.delete_one({"_id": qkey})
        return res.deleted_count > 0

    async def add_miss(self, qkey: str, uid: int | None = None) -> None:
        upd: dict = {"$inc": {"n": 1}}
        if uid and uid > 0:
            upd["$addToSet"] = {"u": int(uid)}
        await self.db.misses.update_one({"_id": qkey[:80]}, upd, upsert=True)

    async def top_misses(self, limit: int = 15) -> list[tuple[str, int]]:
        return [(d["_id"], d["n"]) async for d in self.db.misses.find().sort("n", -1).limit(limit)]

    async def digest_candidates(self, since_ts: float, until_ts: float, min_year: int = 2026) -> list[dict]:
        cur = self.db.films.find({
            "_id": {"$nin": self._hidden_ids()},
            "y": {"$gte": int(min_year)},
            "ts": {"$gt": float(since_ts), "$lte": float(until_ts)},
            "n": {"$gt": 0},
        })
        return [{"fid": d["_id"], "title": d["t"], "year": int(d["y"]), "ts": float(d.get("ts") or 0),
                 "aliases": list(d.get("a", []))} async for d in cur]

    async def digest_window_films(self, since_ts: float, until_ts: float, limit: int = 500) -> list[dict]:
        cur = self.db.films.find({
            "_id": {"$nin": self._hidden_ids()},
            "ts": {"$gt": float(since_ts), "$lte": float(until_ts)},
            "n": {"$gt": 0},
        }).sort("ts", -1).limit(int(limit))
        return [{"fid": d["_id"], "title": d["t"],
                 "year": int(d["y"]) if d.get("y") is not None else None,
                 "ts": float(d.get("ts") or 0), "aliases": list(d.get("a", []))} async for d in cur]

    async def get_films_by_ids(self, fids: list[str], *, include_hidden=False) -> dict[str, dict]:
        ids = list(dict.fromkeys(str(x) for x in fids if x))
        if not ids:
            return {}
        out: dict[str, dict] = {}
        hidden = set() if include_hidden else set(self._hidden_ids())
        ids = [fid for fid in ids if fid not in hidden]
        for i in range(0, len(ids), 500):
            cur = self.db.films.find({"_id": {"$in": ids[i:i + 500]}, "n": {"$gt": 0}})
            async for d in cur:
                y = d.get("y")
                out[str(d["_id"])] = {"fid": str(d["_id"]), "title": d["t"],
                                      "year": int(y) if y is not None else None,
                                      "ts": float(d.get("ts") or 0), "aliases": list(d.get("a", []))}
        return out

    async def demand_records(self) -> tuple[list[dict], list[dict]]:
        reqs = [{"key": d["_id"], "text": d.get("t", d["_id"]), "users": list(d.get("u") or ())}
                async for d in self.db.requests.find({}, {"t": 1, "u": 1})]
        misses = [{"key": d["_id"], "text": d["_id"], "users": list(d.get("u") or ())}
                  async for d in self.db.misses.find({"u.0": {"$exists": True}}, {"u": 1})]
        return reqs, misses

    async def schedule_delete(self, chat: int, mid: int, at: float) -> None:
        await self.db.deletions.insert_one({"c": chat, "m": mid, "at": at})

    async def due_deletes(self, now: float, limit: int = 100) -> list[tuple[object, int, int]]:
        return [(d["_id"], d["c"], d["m"]) async for d in self.db.deletions.find({"at": {"$lte": now}}).limit(limit)]

    async def clear_deletes(self, keys: list) -> None:
        if keys:
            await self.db.deletions.delete_many({"_id": {"$in": keys}})

    async def add_report(self, uid: str, code: str, user: int) -> tuple[int, dict, bool]:
        d = await self.db.reports.find_one({"_id": uid}) or {"u": [], "c": {}}
        new = user not in d["u"]
        if new:
            await self.db.reports.update_one({"_id": uid}, {"$addToSet": {"u": user}, "$inc": {f"c.{code}": 1}},
                                             upsert=True)
            d = await self.db.reports.find_one({"_id": uid})
        return len(d["u"]), d.get("c", {}), new

    async def clear_reports(self, uid: str) -> None:
        await self.db.reports.delete_one({"_id": uid})

    async def note_skips(self, items: list[dict]) -> None:
        from pymongo import UpdateOne
        if not items:
            return
        now = int(time.time())
        for start in range(0, len(items), 500):
            chunk = items[start:start + 500]
            await self.db.skips.bulk_write([
                UpdateOne({"_id": i["uid"]}, {"$set": {"k": i["kind"], "n": (i.get("name") or "")[:100], "c": i["ch"],
                                                       "m": i["mid"], "z": i.get("size", 0), "keep": i.get("keep"),
                                                       "t": now}}, upsert=True) for i in chunk], ordered=False)

    async def clear_skips(self, uids: list[str]) -> None:
        for start in range(0, len(uids), 500):
            await self.db.skips.delete_many({"_id": {"$in": uids[start:start + 500]}})

    async def skip_counts(self) -> dict[str, int]:
        return {k: await self.db.skips.count_documents({"k": k}) for k in SKIP_KINDS}

    @staticmethod
    def _skip_row(d: dict) -> dict:
        return {"uid": d["_id"], "n": d.get("n", ""), "c": d.get("c", 0), "m": d.get("m", 0),
                "z": d.get("z", 0), "keep": d.get("keep")}

    async def skips_page(self, kind: str, page: int, size: int = 10) -> tuple[int, list[dict]]:
        total = await self.db.skips.count_documents({"k": kind})
        cur = self.db.skips.find({"k": kind}).sort([("t", -1), ("_id", 1)]).skip(page * size).limit(size)
        return total, [self._skip_row(d) async for d in cur]

    async def skips_all(self, kind: str) -> list[dict]:
        cur = self.db.skips.find({"k": kind}).sort([("t", -1), ("_id", 1)]).limit(SKIP_CAP)
        return [self._skip_row(d) async for d in cur]

    async def prune_skips(self, cap: int = SKIP_CAP) -> None:
        for kind in SKIP_KINDS:
            extra = await self.db.skips.count_documents({"k": kind}) - cap
            while extra > 0:
                ids = [d["_id"] async for d in self.db.skips.find({"k": kind}, {"_id": 1}).sort("t", 1).limit(min(extra, 5000))]
                if not ids:
                    break
                await self.db.skips.delete_many({"_id": {"$in": ids}})
                extra -= len(ids)

    async def donor_add(self, uid: int, days: int = 90, name: str = "") -> str:
        u = await self.db.users.find_one({"_id": uid}) or {}
        curr = u.get("su")
        try:
            base = date.fromisoformat(curr) if curr and curr >= _today() else date.today()
        except ValueError:
            base = date.today()
        new_date = (base + timedelta(days=days)).isoformat()
        upd = {"su": new_date}
        if name:
            upd["name"] = name
        await self.db.users.update_one({"_id": uid}, {"$set": upd}, upsert=True)
        return new_date

    async def donor_set_join_bypass(self, uid: int, expiry: str) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"jb": expiry}}, upsert=True)

    async def donor_set_clean_files(self, uid: int, expiry: str) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"cf": expiry}}, upsert=True)

    async def donor_remove(self, uid: int) -> bool:
        res = await self.db.users.update_one({"_id": uid}, {"$unset": {"su": ""}})
        return res.modified_count > 0

    async def donor_list(self) -> list[dict]:
        today = _today()
        cur = self.db.users.find({"su": {"$gte": today}}, {"_id": 1, "su": 1, "name": 1, "wall": 1}).sort("su", 1)
        return [{"uid": d["_id"], "su": d["su"], "name": d.get("name", ""), "wall": bool(d.get("wall"))} async for d in cur]

    async def set_wall_name(self, uid: int, name: str) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"wall_name": name[:60]}}, upsert=True)

    async def set_wall_opt_in(self, uid: int, flag: bool) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"wall": flag}}, upsert=True)

    async def get_supporters_wall(self) -> list[str]:
        today = _today()
        cur = self.db.users.find({"su": {"$gte": today}, "wall": True}, {"_id": 1, "name": 1, "wall_name": 1}).sort("_id", 1).limit(100)
        return [_wall_display_name(d, d["_id"]) async for d in cur]

    async def record_survey(self, uid: int, answers: dict) -> None:
        await self.db.users.update_one({"_id": uid}, {"$set": {"sv": True}}, upsert=True)
        inc = {f"totals.{q}.{ans}": 1 for q, ans in answers.items()}
        inc["totals._meta.count"] = 1
        g, a, c = answers.get("gender"), answers.get("age"), answers.get("country")
        if c and g and a:
            cohort_key = f"{c} • {g} • {a}".replace(".", "_")
            inc[f"totals._cohorts.{cohort_key}"] = 1
        await self.db.stats.update_one({"_id": "survey"}, {"$inc": inc}, upsert=True)
        anon_doc = {k: v for k, v in answers.items()}
        anon_doc["date"] = _today()
        await self.db.surveys.insert_one(anon_doc)

    async def get_survey_stats(self) -> dict:
        d = await self.db.stats.find_one({"_id": "survey"}) or {}
        return d.get("totals", {})

    async def add_claim(self, uid: int, name: str, method: str, note: str = "") -> tuple[bool, str]:
        existing = await self.db.claims.find_one({"uid": uid, "status": "pending"})
        if existing:
            return False, str(existing["_id"])
        recent = await self.db.claims.find_one({"uid": uid, "status": "declined", "resolved_at": {"$gt": time.time() - 86400}}, sort=[("resolved_at", -1)])
        if recent:
            return False, str(recent["_id"])
        import uuid
        cid = f"cl_{uuid.uuid4().hex[:8]}"
        await self.db.claims.insert_one({
            "_id": cid,
            "uid": uid,
            "name": name,
            "method": method,
            "note": note,
            "status": "pending",
            "receipt_submitted": False,
            "date": _today()
        })
        return True, cid

    async def list_pending_claims(self, limit: int = 20) -> list[dict]:
        cur = self.db.claims.find({"status": "pending"}).sort("date", 1).limit(max(1, min(limit, 100)))
        rows = []
        async for d in cur:
            d["id"] = d["_id"]
            rows.append(d)
        return rows

    async def pending_claim_for_receipt(self, uid: int) -> dict | None:
        d = await self.db.claims.find_one({"uid": uid, "status": "pending"})
        if d:
            d["id"] = d["_id"]
        return d

    async def submit_claim_receipt(self, cid: str, note: str = "") -> bool:
        res = await self.db.claims.update_one(
            {"_id": cid, "status": "pending", "receipt_submitted": {"$ne": True}},
            {"$set": {"note": note, "receipt_submitted": True}}
        )
        return res.modified_count > 0

    async def reset_claim_receipt(self, cid: str) -> None:
        await self.db.claims.update_one(
            {"_id": cid, "status": "pending"},
            {"$set": {"receipt_submitted": False}}
        )

    async def get_claim(self, cid: str) -> dict | None:
        d = await self.db.claims.find_one({"_id": cid})
        if d:
            d["id"] = d["_id"]
        return d

    async def resolve_claim(self, cid: str, status: str) -> bool:
        res = await self.db.claims.update_one({"_id": cid, "status": "pending"}, {"$set": {"status": status, "resolved_at": time.time()}})
        return res.modified_count > 0

    async def existing_lookalike(self, rec):
        if not rec.size:
            return None
        key = dupe_key(rec.film,rec.size,rec.ext,rec.langs,rec.name,rec.uid)
        async for d in self.db.files.find({"f":rec.film,"z":rec.size},{"f":1,"z":1,"x":1,"l":1,"n":1}):
            if d["_id"] != rec.uid and dupe_key(d["f"],d["z"],d.get("x"),d.get("l",()),d.get("n",""),d["_id"])==key:
                return d["_id"]
        return None

    async def seen_file_ids(self,uids):
        query = {"_id":{"$in":list(uids)}}
        known = {d["_id"] async for d in self.db.files.find(query,{"_id":1})}
        known.update([d["_id"] async for d in self.db.skips.find(query,{"_id":1})])
        return known

    async def latest_indexed_id(self, ch):
        d = await self.db.files.find_one({"c":ch}, {"m":1}, sort=[("m",-1)])
        return int((d or {}).get("m",0))

    async def iter_title_locks(self):
        async for d in self.db.films.find({'locked': True}, {'t': 1, 'y': 1}):
            yield {'fid': d['_id'], 'title': d['t'], 'year': d.get('y')}

    async def set_title_lock(self, fid, title, year, locked):
        await self.db.films.update_one({'_id': fid}, {'$set': {'t': title, 'y': year, 'locked': locked}})

    async def storage_report(self):
        stats = await self.db.command('dbStats')
        lines = [f"Data: {stats.get('dataSize',0)/1e6:.2f} MB", f"Indexes: {stats.get('indexSize',0)/1e6:.2f} MB", f"Logical total: {(stats.get('dataSize',0)+stats.get('indexSize',0))/1e6:.2f} MB"]
        for name in ('files','films','skips'):
            try:
                d = await self.db.command('collStats', name)
                lines.append(f"{name}: {d.get('count',0):,} docs, data {d.get('size',0)/1e6:.2f} MB, indexes {d.get('totalIndexSize',0)/1e6:.2f} MB")
            except Exception:
                lines.append(f'{name}: collection statistics unavailable')
        return '\n'.join(lines)

    async def counts(self) -> dict:
        stats = await self.db.command("dbStats")
        today = _today()
        return {"files": await self.db.files.estimated_document_count(),
                "films": await self.db.films.estimated_document_count(),
                "users": await self.db.users.estimated_document_count(),
                "requests": await self.db.requests.count_documents({"open": True}),
                "supporters": await self.db.users.count_documents({"su": {"$gte": today}}),
                "db_mb": round((stats.get("dataSize", 0) + stats.get("indexSize", 0)) / 1e6)}

