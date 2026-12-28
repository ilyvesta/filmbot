"""Shared runtime state passed to every handler."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field

from config import Config
from index import FilmIndex
from store import FileRec
from movie_cards import MovieCards


LAGOS = timezone(timedelta(hours=1))      # Africa/Lagos has no daylight saving, so a fixed +1 is exact


def lagos_now() -> datetime:
    return datetime.now(LAGOS)


def lagos_day(back: int = 0) -> str:
    return (lagos_now().date() - timedelta(days=back)).isoformat()


class Stats:
    """Counts events in memory; the background job writes the changes to one small document per day."""

    def __init__(self) -> None:
        self.pending: dict[str, dict[str, int]] = {}

    def add(self, key: str, n: int = 1) -> None:
        d = self.pending.setdefault(lagos_day(), {})
        d[key] = d.get(key, 0) + n

    def peek(self, day: str) -> dict[str, int]:
        return dict(self.pending.get(day, {}))

    def drain(self) -> dict[str, dict[str, int]]:
        out, self.pending = self.pending, {}
        return out


@dataclass
class Session:
    owner: int
    query: str
    kind: str                                   # result kind from the index
    hits: list[tuple[str, str, int]]            # (film id, label, file count)
    corrected: bool = False
    year: int | None = None
    year_relaxed: bool = False
    page: int = 0
    film: tuple[str, str, int | None] | None = None   # (fid, title, year) being viewed
    variants: list[FileRec] = field(default_factory=list)
    vpage: int = 0
    qkey: str = ""
    header: str | None = None                   # set for Discover lists
    back: str | None = None                     # callback of the "back" button for lists
    mode: str = ""                              # "remove" while an admin is choosing a file to delete
    group: bool = False                         # in groups anyone may tap the results, not just the searcher
    seen: set = field(default_factory=set)      # films already shown by Surprise me / Shuffle in this session
    pick_order: list = field(default_factory=list)   # this viewer's random order of the hand-picked list
    shuffle: str | None = None                  # "picks" or "wl" while Surprise me / Shuffle is showing a film
    reqs: list = field(default_factory=list)    # request keys listed on the My list page
    poster_fid: str | None = None
    poster_attempted: str | None = None
    note: str = ""                              # one-off line shown above the next film page


class Sessions:
    """Remembers what each results message was showing, so buttons can stay tiny."""

    def __init__(self, cap: int = 4000) -> None:
        self._d: OrderedDict[tuple[int, int], Session] = OrderedDict()
        self._cap = cap

    def put(self, chat: int, msg: int, s: Session) -> None:
        self._d[(chat, msg)] = s
        self._d.move_to_end((chat, msg))
        while len(self._d) > self._cap:
            self._d.popitem(last=False)

    def get(self, chat: int, msg: int) -> Session | None:
        return self._d.get((chat, msg))

    def drop(self, chat: int, msg: int) -> None:
        self._d.pop((chat, msg), None)


class VariantCache:
    """In-memory bounded 15-minute cache of sorted file variants keyed by internal film ID."""

    def __init__(self, ttl: float = 900.0, maxsize: int = 5000) -> None:
        self.ttl = ttl
        self.maxsize = maxsize
        self._data: OrderedDict[str, tuple[float, tuple[FileRec, ...]]] = OrderedDict()
        self.revision = 0

    def _prune(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._data.items() if exp <= now]
        for k in expired:
            self._data.pop(k, None)

    def get(self, fid: str, now: float | None = None) -> list[FileRec] | None:
        ts_now = time.monotonic() if now is None else now
        item = self._data.get(fid)
        if not item:
            return None
        exp, recs = item
        if exp <= ts_now:
            self._data.pop(fid, None)
            return None
        self._data.move_to_end(fid)
        return list(recs)

    def set(self, fid: str, variants: list[FileRec], now: float | None = None) -> None:
        ts_now = time.monotonic() if now is None else now
        self._data[fid] = (ts_now + self.ttl, tuple(variants))
        self._data.move_to_end(fid)
        if len(self._data) > self.maxsize:
            self._prune(ts_now)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def invalidate(self, fid: str | None) -> None:
        if fid:
            self.revision += 1
            self._data.pop(fid, None)

    def clear(self) -> None:
        self.revision += 1
        self._data.clear()


class Ctx:
    def __init__(self, cfg: Config, store, index: FilmIndex) -> None:
        self.cfg, self.store, self.index = cfg, store, index
        self.sessions = Sessions()
        self.ready = False
        self.load_error: str | None = None
        self.bot_username = ""
        self.bot_id = None
        self.banned: set[int] = set()
        self.index_job: dict | None = None
        self.catalogue_lock = asyncio.Lock()
        self.auto_queue = None
        self.catchup_high = {}
        self.catchup_initial = {}
        self.title_locks = {}
        self.title_routes = {}
        self.stats = Stats()
        self.seen_day: tuple[str, set[int]] = ("", set())
        self.private_seen_day = ("",set())
        self.invite_tasks = set()
        self.search_pending: dict[int, int] = {}
        self.hit_pending = {}
        self.hit_unconfirmed = 0
        self.perf = {}
        self.variant_hits = self.variant_misses = 0
        self.stats_lock = asyncio.Lock()
        self.wl_cache: dict[int, list[str]] = {}
        self.card_prefs: dict[int,bool] = {}
        self.cards=MovieCards()
        self.variant_cache = VariantCache()
        self.expiry: dict[tuple[int, int], float] = {}
        self.join_ok: dict[tuple[int, int], float] = {}        # (user, channel) -> until when "joined" is trusted
        self.join_requested: set[tuple[int, int]] = set()      # (user, channel) with a pending join request
        self.pending: dict[int, dict] = {}                     # user -> what they were doing when asked to join
        self.pending_dedupe: list | None = None
        self.pending_purge: list | None = None
        self.maintenance: str | None = None        # "indexing", "purge"...: heavy jobs never overlap
        self.top_cache: tuple[float, list] | None = None
        self._settings: tuple[float, dict] | None = None
        self._last_search: dict[int, float] = {}
        self._warned: set[str] = set()
        self.pending_stars_amount: set[int] = set()
        self.pending_donation_replies: dict[int, str] = {}
        self.pending_claim_days: dict[int, str] = {}
        self.pending_claim_bypass: set[int] = set()
        self.pending_donation_contact: dict[int, str] = {}
        self.pending_curated: dict[int, dict] = {}
        self.pending_digest_channel: set[int] = set()
        self.pending_digest_setting: dict[int, dict] = {}
        self.digest_drafts: dict[int, dict] = {}

    def is_admin(self, uid: int) -> bool:
        return uid in self.cfg.admins

    async def is_supporter(self, uid: int) -> bool:
        """Whether this Telegram user has an active supporter period."""
        if uid <= 0:
            return False
        user = await self.store.get_user(uid) or {}
        expiry = user.get("su")
        return bool(expiry and expiry >= lagos_day())

    async def has_clean_files(self, uid: int) -> bool:
        """Whether this user has an active benefit that removes the standard file footer."""
        if uid <= 0:
            return False
        user = await self.store.get_user(uid) or {}
        today = lagos_day()
        return bool(user.get("su") and user["su"] >= today and user.get("cf") and user["cf"] >= today)

    async def has_join_bypass(self, uid: int) -> bool:
        """Only contributors whose qualifying bypass period is still active skip force-join."""
        if uid <= 0:
            return False
        user = await self.store.get_user(uid) or {}
        today = lagos_day()
        return bool(user.get("su") and user["su"] >= today and user.get("jb") and user["jb"] >= today)

    async def settings(self) -> dict:
        now = time.monotonic()
        if self._settings is None or now - self._settings[0] > 30:
            self._settings = (now, await self.store.settings())
        return self._settings[1]

    async def set_setting(self, key: str, value) -> None:
        await self.store.set_setting(key, value)
        self._settings = None

    def throttled(self, uid: int, gap: float = 1.0) -> bool:
        now = time.monotonic()
        if now - self._last_search.get(uid, 0.0) < gap:
            return True
        self._last_search[uid] = now
        if len(self._last_search) > 20000:
            self._last_search.clear()
        return False

    def watch(self, chat: int, msg: int, minutes: int) -> None:
        """Delete this bot message `minutes` from now (pushed back whenever the user taps it)."""
        if minutes:
            self.expiry[(chat, msg)] = time.monotonic() + minutes * 60

    def due(self) -> list[tuple[int, int]]:
        now = time.monotonic()
        gone = [k for k, t in self.expiry.items() if t <= now]
        for k in gone:
            del self.expiry[k]
            self.sessions.drop(*k)
        return gone

    JOIN_CACHE_SECONDS = 300
    PENDING_SECONDS = 300
    MAX_FORCE_SUB = 4

    def joined_recently(self, uid: int, chat: int) -> bool:
        return self.join_ok.get((uid, chat), 0) > time.monotonic()

    def mark_joined(self, uid: int, chat: int) -> None:
        """Only "joined" is ever remembered, never "not joined", so joining takes effect at once."""
        if len(self.join_ok) > 50000:
            self.join_ok.clear()
        self.join_ok[(uid, chat)] = time.monotonic() + self.JOIN_CACHE_SECONDS

    async def _persist_join_request(self, uid: int, chat: int) -> None:
        db = getattr(self.store, "db", None)
        if db is not None:
            try:
                await db["join_requests"].update_one(
                    {"_id": f"{chat}:{uid}"},
                    {"$set": {"uid": uid, "chat": chat, "at": time.time()}},
                    upsert=True,
                )
            except Exception:
                logging.getLogger("moviebot").warning("could not save join request", exc_info=True)

    def note_join_request(self, uid: int, chat: int) -> None:
        """Remember a pending join request as satisfying force-join."""
        if len(self.join_requested) > 50000:
            self.join_requested.clear()
        self.join_requested.add((uid, chat))
        self.mark_joined(uid, chat)
        if getattr(self.store, "db", None) is not None:
            try:
                asyncio.get_running_loop().create_task(self._persist_join_request(uid, chat))
            except RuntimeError:
                pass

    async def anote_join_request(self, uid: int, chat: int) -> None:
        """Remember a pending join request and persist to DB when available."""
        if len(self.join_requested) > 50000:
            self.join_requested.clear()
        self.join_requested.add((uid, chat))
        self.mark_joined(uid, chat)
        await self._persist_join_request(uid, chat)

    def has_join_request(self, uid: int, chat: int) -> bool:
        return (uid, chat) in self.join_requested

    async def check_join_request(self, uid: int, chat: int) -> bool:
        if (uid, chat) in self.join_requested:
            return True
        db = getattr(self.store, "db", None)
        if db is None:
            return False
        try:
            ok = await db["join_requests"].find_one({"_id": f"{chat}:{uid}"}, {"_id": 1}) is not None
            if ok:
                self.join_requested.add((uid, chat))
            return ok
        except Exception:
            return False

    def set_pending(self, uid: int, action: dict, missing: set[int]) -> None:
        if len(self.pending) > 5000:
            self.pending.clear()
        self.pending[uid] = {**action, "missing": set(missing), "until": time.monotonic() + self.PENDING_SECONDS}

    def get_pending(self, uid: int) -> dict | None:
        p = self.pending.get(uid)
        if p and p["until"] < time.monotonic():
            del self.pending[uid]
            return None
        return p

    async def subs(self) -> list[dict]:
        """Force-join channels, [{chat, link, title}]. Moves the old single setting across on first use."""
        s = await self.settings()
        subs = list(s.get("force_subs") or [])
        old = s.get("force_sub")
        if old:
            if not any(c["chat"] == old["chat"] for c in subs):
                subs.append(old)
            await self.set_setting("force_subs", subs)
            await self.set_setting("force_sub", None)
        return subs

    async def track_user(self, uid: int, client=None, private=False) -> None:
        """Track calendar days of use once daily; prompt only in the user's private chat."""
        day=lagos_day()
        if self.seen_day[0]!=day:self.seen_day=(day,set())
        if uid not in self.seen_day[1]:
            self.seen_day[1].add(uid)
            try:
                new,first_today=await self.store.touch_user(uid,day)
            except Exception:
                self.seen_day[1].discard(uid)
                raise
            if new:self.stats.add("n")
            if first_today:self.stats.add("u")
        if private and client is not None:
            if self.private_seen_day[0]!=day:self.private_seen_day=(day,set())
            if uid not in self.private_seen_day[1] and len(self.invite_tasks)<128:
                self.private_seen_day[1].add(uid)
                from engagement_invites import maybe_invite
                task=asyncio.create_task(maybe_invite(self,client,uid,day))
                self.invite_tasks.add(task)
                task.add_done_callback(self.invite_tasks.discard)

    def count_search(self, uid: int) -> None:
        self.stats.add("s")
        self.search_pending[uid] = self.search_pending.get(uid, 0) + 1

    def queue_hit(self, fid: str) -> None:
        from store import _today
        key = (_today(), self.index.resolve(fid))
        if key not in self.hit_pending and len(self.hit_pending) >= 4096:
            self.hit_unconfirmed += 1
            return
        self.hit_pending[key] = self.hit_pending.get(key, 0) + 1

    def observe(self, name, elapsed):
        row = self.perf.setdefault(name, [0, 0., 0., [0]*8])
        row[0] += 1; row[1] += elapsed; row[2] = max(row[2],elapsed)
        limits = (.1,.3,.5,1,2,5,10)
        row[3][next((i for i,v in enumerate(limits) if elapsed<=v),7)] += 1
        if elapsed >= 5:
            logging.getLogger("moviebot").warning("slow operation %s %.2fs",name,elapsed)

    def performance_lines(self):
        out = []
        limits = ("0.1","0.3","0.5","1","2","5","10",">10")
        for name,(n,total,maximum,bins) in sorted(self.perf.items()):
            count=0
            for i,v in enumerate(bins):
                count += v
                if count >= n*.95: break
            out.append(f"{name}: {n} · mean {total/n:.3f}s · p95 bucket {limits[i]}s · max {maximum:.3f}s")
        out.append(f"Variant cache: {self.variant_hits} hits / {self.variant_misses} misses")
        out.append(f"Popularity pending: {sum(self.hit_pending.values())} · unconfirmed/dropped: {self.hit_unconfirmed}")
        return out

    async def flush_stats(self) -> None:
        async with self.stats_lock:
            hits, self.hit_pending = self.hit_pending, {}
            items = list(hits.items())
            for start in range(0,len(items),100):
                batch = dict(items[start:start+100])
                try:
                    await self.store.add_hit_counts(batch)
                except asyncio.CancelledError:
                    self.hit_unconfirmed += sum(n for _,n in items[start:])
                    raise
                except Exception:
                    self.hit_unconfirmed += sum(batch.values())
                    logging.getLogger("moviebot").exception("popularity batch unconfirmed; not retrying increments")
            for day, deltas in self.stats.drain().items():
                await self.store.stats_add(day, deltas)
            pending, self.search_pending = self.search_pending, {}
            if pending:
                await self.store.add_search_counts(pending)

    async def watchlist(self, uid: int) -> list[str]:
        if uid not in self.wl_cache:
            if len(self.wl_cache) > 5000:
                self.wl_cache.clear(); self.card_prefs.clear()
            user=await self.store.get_user(uid) or {}
            self.wl_cache[uid] = list(user.get("wl", []))
            self.card_prefs[uid]=bool(user.get("compact_cards"))
        return list(dict.fromkeys(self.index.resolve(fid) for fid in self.wl_cache[uid]))

    async def compact_cards(self,uid: int) -> bool:
        if uid not in self.card_prefs:
            if len(self.card_prefs)>=5000: self.card_prefs.clear()
            user=await self.store.get_user(uid) or {}
            self.card_prefs[uid]=bool(user.get("compact_cards"))
        return self.card_prefs[uid]

    async def set_compact_cards(self,uid: int,value: bool):
        await self.store.set_compact_cards(uid,value)
        if len(self.card_prefs)>=5000: self.card_prefs.clear()
        self.card_prefs[uid]=value

    async def save_watchlist(self, uid: int, ids: list[str]) -> None:
        self.wl_cache[uid] = ids
        await self.store.set_watchlist(uid, ids)

    @staticmethod
    def cap_for(user: dict) -> int:
        su = user.get("su")
        return 50 if su and su >= lagos_day() else 20

    async def watchlist_cap(self, uid: int) -> int:
        return self.cap_for(await self.store.get_user(uid))

    def first_time(self, key: str) -> bool:
        """True only once per process for this key (stops alert spam)."""
        if key in self._warned:
            return False
        self._warned.add(key)
        return True

    def deep_link(self, uid: str) -> str:
        return f"https://t.me/{self.bot_username}?start=f_{uid}"
