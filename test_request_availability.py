import unittest
from types import SimpleNamespace as N
from unittest.mock import AsyncMock, Mock, patch

from index import FilmIndex
from store import MemoryStore, FileRec, DEFAULTS
from request_availability import assess, parse_request, valid_reason


class RequestFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ctx = N(index=FilmIndex(),store=MemoryStore(),ready=True,bot_username="film_bot",
                     settings=AsyncMock(return_value=DEFAULTS),stats=N(add=Mock()),
                     is_supporter=AsyncMock(return_value=False))
        self.n = 0

    def film(self, title, year, **kwargs):
        return self.ctx.index.add_film(title,year,file_count=1,**kwargs)

    def file(self, film, **kwargs):
        self.n += 1
        args = dict(uid=str(self.n),film=film.id,ch=-1,mid=self.n,
                    res="720p",ext="mkv",name="Full.Movie.720p.mkv",tg_file_id="test-reference")
        rec = FileRec(**(args|kwargs))
        self.ctx.store.files[rec.uid] = rec
        return rec

    async def check(self, query, state, film=None):
        d = await assess(self.ctx,query)
        self.assertEqual(d.state,state,query)
        if film:
            self.assertEqual([f.id for f in d.films],[film.id])
        return d


class RequestPolicy(RequestFixture):
    async def test_exact_and_wrong_year(self):
        f=self.film("The Example",2020)
        self.file(f)
        await self.check("example", "available", f)
        await self.check("The Example (2020)", "available", f)
        await self.check("Example 2021", "allow")
        await self.check("Example — please", "available", f)
        await self.check("Example — festival cut", "allow")
        await self.check("Example — a special archival print", "allow")
        await self.check("please add Example", "available", f)
        await self.check("Example please", "available", f)
        await self.check("Exampel", "allow") # don't suppress a different title on a typo guess
        self.ctx.ready=False
        await self.check("Example","unready")

    async def test_ambiguity_and_yearless_shadow(self):
        f=self.film("The Example",2020)
        self.file(f)
        u=self.film("Example",None)
        self.file(u)
        await self.check("Example","available",f)
        self.film("Example",1990) # even without a confirmed file this may be the requested remake
        await self.check("Example","choose")
        await self.check("Example 1990","allow")
        await self.check("Example (2020)","available",f)

    async def test_reviewed_alias_and_literal_numeric_title(self):
        f=self.film("Dune",2021)
        self.file(f)
        await self.check("Dune: Part One 2021","available",f)
        await self.check("Dune part one 1984","allow")
        g=self.film("November 1963",2026)
        self.file(g)
        await self.check("November 1963","available",g)
        await self.check("November 1963 (2026)","available",g)

    async def test_reference_and_media_guards(self):
        f=self.film("Example",2020)
        self.file(f,tg_file_id=None)
        self.file(f,source_state="missing")
        self.file(f,source_state="mismatch")
        self.file(f,name="Example.Trailer.mp4",ext="mp4")
        self.file(f,name="Example.sample.mkv")
        self.file(f,name="Example.srt",ext="srt")
        await self.check("Example","allow")
        self.file(f,tg_file_id=None,source_state="verified")
        await self.check("Example","available",f)
        await self.check("Example — file won't download","allow")

    async def test_version_requirements_same_file(self):
        f=self.film("Mysterious Skin",2004)
        self.file(f,res="720p",langs=("Hindi",),codec="x265")
        self.file(f,res="1080p",langs=("English",),codec="x264")
        self.file(f,res="1080p",langs=("Hindi",),ext="srt")
        await self.check("Mysterious Skin 1080p","available",f)
        await self.check("Mysterious Skin (2004) — Hindi 1080p","allow")
        await self.check("Mysterious Skin (2004) — x265 1080p","allow")
        await self.check("Mysterious Skin — English subtitles","allow")
        await self.check("Mysterious Skin — Hindi subtitles","available",f)
        await self.check("Mysterious Skin — 4k","allow")
        await self.check("Mysterious Skin — MP4","allow")
        await self.check("Mysterious Skin — director's cut","allow")
        await self.check("Mysterious Skin — English dubbed","allow")
        self.file(f,res="1080p",langs=("Hindi",),codec="x265",ext="mp4",tags=("Dubbed",))
        await self.check("Mysterious Skin — Hindi dubbed MP4 1080p x265","available",f)

    async def test_subtitle_is_not_video_and_no_unproven_language(self):
        f=self.film("Bones and All",2022)
        self.file(f,ext="srt",res="1080p",langs=())
        await self.check("Bones and All subs","available",f)
        await self.check("Bones and All english subtitles","allow")
        await self.check("Bones and All 1080p","allow")
        await self.check("Bones and All — SRT 1080p","available",f)

    async def test_series_hint_does_not_override_film(self):
        await self.check("Game of Thrones","series")
        await self.check("Any Show S02E03","series")
        await self.check("CIA 2026","series")
        f=self.film("CIA",2017)
        self.file(f)
        await self.check("CIA 2017","available",f)
        await self.check("CIA 2021","allow")

    async def test_reason_and_literal_words(self):
        for reason in ("1080p", "Hindi audio", "English subtitles", "MP4", "file won't download",
                       "smaller file", "Dolby Atmos", "director's cut", "open matte"):
            self.assertTrue(valid_reason(reason),reason)
        for reason in ("please", "different version", "send me the movie", "I want this film",
                       "request", "better quality", "another version please"):
            self.assertFalse(valid_reason(reason),reason)
        f=self.film("The English",2022)
        self.file(f)
        await self.check("The English","available",f)
        self.assertEqual(parse_request("Film (2020) — English audio").year,2020)
        self.assertEqual(parse_request("Film — 4K").quality,"2160p")

    async def test_acknowledgements_do_not_close_new_or_failed_subscribers(self):
        st=self.ctx.store
        await st.add_request("a","Example",1)
        await st.add_request("a","Example",2)
        req=(await st.open_requests())[0]
        await st.record_request_notice(req,1)
        self.assertFalse(await st.close_notified_request(req))
        await st.record_request_notice(req,2)
        await st.add_request("a","Example",3)
        self.assertFalse(await st.close_notified_request(req))
        await st.record_request_notice(req,3)
        self.assertTrue(await st.close_notified_request(req))
        await st.add_request("a","Example",1)
        self.assertFalse(await st.record_request_notice(req,1))
        self.assertFalse(await st.close_notified_request(req))


class RequestHandlers(RequestFixture):
    # Test actual handlers as well, using the repo's Telegram stub when needed.
    async def test_duplicate_and_normal_request_callbacks(self):
        from handlers import _request
        from ctx import Session
        f=self.film("Example",2020)
        self.file(f)
        cb=N(from_user=N(id=1),answer=AsyncMock())
        client=N(send_message=AsyncMock())
        with patch("handlers.notify_inbox",AsyncMock(return_value=True)) as inbox:
            await _request(self.ctx,client,cb,Session(1,"Example","none",[]),False)
            self.assertEqual(await self.ctx.store.open_requests(),[])
            self.assertIn("film_"+f.id,client.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0].url)
            inbox.assert_not_awaited()
            await _request(self.ctx,client,cb,Session(1,"Example 1080p","none",[]),False)
            self.assertEqual((await self.ctx.store.open_requests())[0]["text"],"Example 1080p")
            inbox.assert_awaited_once()

    async def test_reconcile_actual_notification_and_retry(self):
        from handlers import reconcile_requests_once
        f=self.film("Example",2020)
        self.file(f)
        st=self.ctx.store
        await st.add_request("a","Example",1)
        await st.add_request("a","Example",2)
        await st.add_request("b","Example 1080p",3)
        await st.add_request("c","Example — file won't download",4)
        async def send(uid,*args,**kw):
            if uid==2:
                raise RuntimeError("not reachable")
        client=N(send_message=AsyncMock(side_effect=send))
        self.assertEqual(await reconcile_requests_once(self.ctx,client),1)
        self.assertFalse((await st.get_request("a"))["open"])
        self.assertEqual((await st.get_request("a"))["notified"],[1])
        self.assertEqual(client.send_message.await_count,2)
        self.ctx._request_notice_backoff={}
        client.send_message=AsyncMock()
        self.assertEqual(await reconcile_requests_once(self.ctx,client),0)
        self.assertEqual(client.send_message.await_count,1)
        self.assertEqual(client.send_message.await_args.args[0],2)
        self.assertTrue((await st.get_request("b"))["open"])
        self.assertTrue((await st.get_request("c"))["open"])

    async def test_startup_cleanup_wrong_bot_and_invalid_not_missing(self):
        from handlers import reconcile_requests_once
        st=self.ctx.store
        for key,text in [("a","Game of Thrones"),("b","From"),("c","!!!"),("d","Unknown Movie"),("e","Some Show S01E04")]:
            await st.add_request(key,text,1)
        client=N(send_message=AsyncMock())
        self.assertEqual(await reconcile_requests_once(self.ctx,client),3)
        self.assertEqual({r["key"] for r in await st.open_requests()},{"b","d"})
        self.assertEqual(st.reqs["a"]["resolution"],"wrong_bot")
        self.assertEqual(st.reqs["c"]["resolution"],"invalid")
        self.assertEqual(client.send_message.await_count,2)

    async def test_notification_cap_does_not_hold_queue_and_terminal_failure(self):
        from handlers import reconcile_requests_once
        f=self.film("Example",2020);self.file(f)
        st=self.ctx.store
        for uid in (1,2,3):await st.add_request("a","Example",uid)
        class UserIsBlocked(Exception):pass
        client=N(send_message=AsyncMock(side_effect=UserIsBlocked()))
        self.assertEqual(await reconcile_requests_once(self.ctx,client,notice_cap=1),1)
        self.assertFalse((await st.get_request("a"))["open"])
        self.assertEqual(st.reqs["a"]["notice_failed"],[1])
        client.send_message=AsyncMock()
        await reconcile_requests_once(self.ctx,client)
        self.assertFalse(st.reqs["a"]["notice_pending"])
        self.assertEqual(client.send_message.await_count,2)


class AdminRequestLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_title_exact_and_opaque_key(self):
        from request_resolution import find_admin_request
        st = MemoryStore()
        await st.add_request("michael", "Michael", 1)
        await st.add_request("michael jackson", "Michael Jackson", 2)
        await st.add_request("rq-opaque", "A Very Long Title", 3)
        self.assertEqual([r["key"] for r in await find_admin_request(st, "michael jackson")], ["michael jackson"])
        self.assertEqual([r["key"] for r in await find_admin_request(st, "MICHAEL JACKSON")], ["michael jackson"])
        self.assertEqual([r["key"] for r in await find_admin_request(st, "A Very Long Title")], ["rq-opaque"])
        self.assertEqual([r["key"] for r in await find_admin_request(st, "rq-opaque")], ["rq-opaque"])
        self.assertEqual(await find_admin_request(st, "jackson"), [])
        self.assertTrue((await st.get_request("michael"))["open"])

    async def test_ambiguous_titles_are_not_guessed(self):
        from request_resolution import find_admin_request
        st = MemoryStore()
        await st.add_request("first-id", "Same Title", 1)
        await st.add_request("second-id", "Same Title", 2)
        self.assertEqual({r["key"] for r in await find_admin_request(st, "Same Title")}, {"first-id", "second-id"})


class LegacyRequestProbeTests(RequestFixture):
    async def test_verified_reference_closes_only_matching_request(self):
        from handlers import reconcile_requests_once
        f = self.film("Michael", 2026)
        self.file(f, tg_file_id=None, name="Michael.2026.720p.mkv")
        rec = next(iter(self.ctx.store.files.values()))
        await self.ctx.store.add_request("a", "Michael Jackson 2026", 1)
        await self.ctx.store.add_request("b", "Michael Jackson 2026 1080p", 2)
        message = N(document=N(file_unique_id=rec.uid, file_id="reusable-id"))
        client=N(get_messages=AsyncMock(return_value=message),send_message=AsyncMock())
        self.assertEqual(await reconcile_requests_once(self.ctx,client),1)
        self.assertFalse((await self.ctx.store.get_request("a"))["open"])
        self.assertTrue((await self.ctx.store.get_request("b"))["open"])
        self.assertEqual(client.get_messages.await_count,1)

    async def test_unmatched_or_deleted_reference_does_not_close(self):
        from handlers import reconcile_requests_once
        f=self.film("Example",2020)
        self.file(f,tg_file_id=None)
        await self.ctx.store.add_request("a","Example",1)
        client=N(get_messages=AsyncMock(return_value=N(document=N(file_unique_id="other",file_id="wrong"))),send_message=AsyncMock())
        self.assertEqual(await reconcile_requests_once(self.ctx,client),0)
        self.assertTrue((await self.ctx.store.get_request("a"))["open"])
        self.assertEqual(await reconcile_requests_once(self.ctx,client),0)
        self.assertEqual(client.get_messages.await_count,1)
