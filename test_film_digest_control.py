import unittest
from datetime import datetime,date
from types import SimpleNamespace as N
from unittest.mock import AsyncMock
from pymongo.errors import DuplicateKeyError
from film_release_schedule import LAGOS,release_events,status,discover
from film_digest_control import due,choose,publish

def now(hour=13,day=12):return datetime(2026,12,day,hour,tzinfo=LAGOS)

class MemoryCollection:
    def __init__(self):self.docs={}
    async def find_one(self,q):return self.docs.get(q['_id'])
    async def insert_one(self,d):
        if d["_id"] in self.docs:raise DuplicateKeyError("duplicate")
        self.docs[d["_id"]]=dict(d)
    async def update_one(self,q,u,upsert=False):
        self.docs.setdefault(q["_id"],{}).update(u["$set"])

class FilmDigestTests(unittest.IsolatedAsyncioTestCase):
    def test_regional_release_types(self):
        data={"results":[{"iso_3166_1":"US","release_dates":[{"type":3,"release_date":"2026-12-08T00:00:00Z"},{"type":4,"release_date":"2026-12-15T00:00:00Z"},{"type":1,"release_date":"2026-12-01T00:00:00Z"}]}]}
        events=release_events(data,date(2026,12,1),date(2026,12,20))
        self.assertEqual([e["kind"] for e in events],["theatrical","digital"])
        self.assertEqual(status({"events":events},now()),"upcoming_home")
        self.assertEqual(status({"events":events[:1]},now()),"theatrical_only")
        self.assertEqual(status({"events":events,"available":True},now()),"available")
        self.assertEqual(status({"events":events,"fid":"x"},now(day=18)),"missing")
        self.assertEqual(status({"events":events},now(day=18)),"identity_review")
    def test_popularity_and_curation(self):
        rows={"a":{"popularity":5},"b":{"popularity":100},"c":{"popularity":20},"d":{"popularity":1}}
        self.assertEqual(choose(rows,2,["a"],["b"]),["c","a"])
        self.assertEqual(choose(rows,3,[],[]),["b","c","a"])
        self.assertIsNone(due(now(12)))
        self.assertEqual(due(now()),now().timestamp())
    async def test_duplicate_guard(self):
        c=MemoryCollection();s={"digest_enabled":True,"digest_channel":-100,"digest_last_cutoff":1}
        def ctx():return N(store=N(db={"film_digest_control":c},settings=AsyncMock(return_value=s)))
        d={"mode":"new","since":1,"until":2,"order":["a"]}
        send=AsyncMock(return_value=(True,"ok"))
        self.assertTrue((await publish(ctx(),None,d,send,now()))[0])
        self.assertFalse((await publish(ctx(),None,d,send,now()))[0])
        send.assert_awaited_once()
    async def test_uncertain_delivery_is_held(self):
        c=MemoryCollection();s={"digest_enabled":True,"digest_channel":-100,"digest_last_cutoff":1}
        ctx=N(store=N(db={"film_digest_control":c},settings=AsyncMock(return_value=s)))
        d={"mode":"new","since":1,"until":2,"order":["a"]}
        send=AsyncMock(side_effect=RuntimeError("uncertain"))
        self.assertFalse((await publish(ctx,None,d,send,now()))[0])
        self.assertEqual(c.docs["publish:2026-12-12"]["status"],"review")
        self.assertFalse((await publish(ctx,None,d,send,now()))[0])
        send.assert_awaited_once()
    async def test_discover_uses_regional_release_types_and_details(self):
        class Fake:
            calls=0
            async def get(self,path,params=None):
                self.calls+=1
                if path.startswith("trending/"):return {"results":[]}
                if path=="discover/movie":
                    assert params["with_release_type"] in ("4|5","2|3")
                    return {"results":[{"id":1,"popularity":12}],"total_pages":1}
                if path=="movie/1":return {"id":1,"title":"Example","popularity":12,"release_date":"2026-12-01","release_dates":{"results":[{"iso_3166_1":"NG","release_dates":[{"type":4,"release_date":"2026-12-12T00:00:00Z"}]}]}}
                raise AssertionError(path)
        d=await discover(Fake(),now())
        self.assertEqual(len(d["movies"]),1)
        self.assertEqual(d["movies"][0]["events"],[{"date":"2026-12-12","kind":"digital","region":"NG"}])

    async def test_external_token_matches_runtime(self):
        from tools.film_digest_fallback import TelegramAPI
        client=TelegramAPI(None,"test-only")
        client.request=AsyncMock(return_value={"id":12,"is_bot":True,"username":"ExampleBot"})
        with self.assertRaises(RuntimeError):
            await client.verify({"bot_id":13})
        await client.verify({"bot_id":12})
        self.assertEqual(client.me.username,"ExampleBot")
        client.request=AsyncMock(return_value={"message_id":7})
        self.assertEqual((await client.send_message(-100,"Example")).id,7)
        client.request.assert_awaited_once()

    async def test_briefing_is_private_and_once_per_day(self):
        from film_digest_control import briefing
        from unittest.mock import patch
        c=MemoryCollection()
        ctx=N(store=N(db={"film_digest_control":c}),settings=AsyncMock(return_value={}))
        data={"movies":[{"title":"Example","events":[{"kind":"digital","date":"2026-12-13","region":"NG"}],"fid":"x"}]}
        with patch("film_digest_control.snapshot",AsyncMock(return_value=data)),patch("film_release_schedule.reconcile",AsyncMock(return_value=data)),patch("handlers.notify_admins",AsyncMock()) as notify:
            await briefing(ctx,None,now(7))
            notify.assert_not_awaited()
            await briefing(ctx,None,now(8))
            await briefing(ctx,None,now(9))
            notify.assert_awaited_once()
            self.assertIn("Example",notify.await_args.args[2])

    def test_cinema_calendar_includes_films_already_available(self):
        from film_digest_control import schedule_text
        data={"movies":[{"title":"Example","available":True,"events":[{"kind":"theatrical","date":"2026-12-13","region":"NG"}]}]}
        self.assertIn("Example",schedule_text(data,"cinema",now()))

    async def test_recent_scores_require_exact_title_and_year(self):
        from film_release_schedule import score_recent
        from unittest.mock import patch
        store=N(digest_window_films=AsyncMock(return_value=[
            {"fid":"a","title":"Example","year":2026},
            {"fid":"b","title":"Ambiguous","year":2026},
            {"fid":"c","title":"Yearless","year":None}]))
        async def get(path,params=None):
            title=params["query"]
            hits=[{"id":42,"title":title,"release_date":"2026-01-01","popularity":123}]
            if title=="Ambiguous":hits.append(dict(hits[0],id=43))
            return {"results":hits,"total_pages":1}
        with patch("movie_cards.MovieCards",return_value=N(rows={},get=lambda *a:None)):
            data=await score_recent(store,{"movies":[]},N(get=get))
        self.assertEqual(set(data["recent_scores"]),{"a"})
        self.assertEqual(data["recent_scores"]["a"]["popularity"],123)
        self.assertEqual(data["score_summary"]["unresolved"],2)

    async def test_score_cache_does_not_accept_changed_identity(self):
        from film_digest_control import scores,scheduled_home_ids
        from unittest.mock import patch
        ctx=N(store=N(get_films_by_ids=AsyncMock(return_value={"a":{"title":"Other","year":2026},"b":{"title":"Example","year":2026}})))
        data={"movies":[{"fid":"c","popularity":100,"events":[{"kind":"theatrical"}]},{"fid":"d","popularity":9,"events":[{"kind":"digital"}]}],
              "recent_scores":{"a":{"title":"Example","year":2026,"popularity":20},"b":{"title":"Example","year":2026,"popularity":30}}}
        with patch("film_digest_control.snapshot",AsyncMock(return_value=data)):
            self.assertEqual(await scores(ctx),{"b":30,"c":100,"d":9})
            self.assertEqual(await scheduled_home_ids(ctx),{"d"})

    async def test_reconcile_unseeded_exact_dated_movie(self):
        from index import film_id
        from film_release_schedule import reconcile
        from unittest.mock import patch
        fid=film_id("paper tiger",2026)
        row={"tmdb":42,"title":"Paper Tiger","premiere":"2026-11-13","events":[]}
        doc={"title":"Paper Tiger","year":2026}
        store=N(get_films_by_ids=AsyncMock(return_value={fid:doc}),film_files=AsyncMock(return_value=[N(ext="mkv")]))
        with patch("movie_cards.MovieCards",return_value=N(rows={},get=lambda *a:None)):
            await reconcile(store,{"movies":[row]})
            self.assertEqual(row["fid"],fid)
            self.assertTrue(row["available"])
            store.film_files.return_value=[N(ext="srt")]
            await reconcile(store,{"movies":[row]})
            self.assertFalse(row["available"])
            doc["year"]=1975
            await reconcile(store,{"movies":[row]})
            self.assertIsNone(row["fid"])

    def test_upcoming_exact_title_year_and_no_cinema_promise(self):
        from film_release_schedule import upcoming_match
        row={"tmdb":42,"title":"Ray Gunn","premiere":"2026-12-02",
             "events":[{"date":"2026-12-18","kind":"digital","region":"US"}]}
        data={"movies":[row]}
        self.assertIs(upcoming_match(data,"Raygun",now(day=18)),row)
        self.assertIsNone(upcoming_match(data,"Ray Gunn 2025",now(day=18)))
        self.assertIsNone(upcoming_match(data,"Ray Gunn",now(day=19)))
        self.assertIsNone(upcoming_match({"movies":[row,dict(row,tmdb=43)]},"Ray Gunn",now(day=18)))
        self.assertIsNone(upcoming_match({"movies":[dict(row,available=True)]},"Ray Gunn",now(day=18)))
        self.assertIsNone(upcoming_match({"movies":[dict(row,events=[dict(row["events"][0],kind="theatrical")])]},"Ray Gunn",now(day=18)))

    async def test_notice_live_availability_and_no_provider_call(self):
        from film_digest_control import upcoming_notice
        from unittest.mock import patch
        row={"tmdb":42,"title":"Ray Gunn","premiere":"2026-12-02",
             "events":[{"date":"2026-12-18","kind":"digital","region":"US"}]}
        ctx=N(store=N())
        row["available"]=False
        with patch("film_digest_control.snapshot",AsyncMock(return_value={"movies":[row]})),patch("film_release_schedule.reconcile",AsyncMock(return_value={"movies":[row]})) as check:
            self.assertIn("18 December 2026",await upcoming_notice(ctx,"Raygun",now(day=18)))
            check.return_value={"movies":[dict(row,available=True)]}
            self.assertIsNone(await upcoming_notice(ctx,"Raygun",now(day=18)))

    async def test_two_language_titles_prove_presence_without_selecting_id(self):
        from index import film_id
        from film_release_schedule import reconcile
        from unittest.mock import patch
        a,b=film_id("proxies",2026),film_id("en nombre de otro",2026)
        row={"tmdb":42,"title":"Proxies","original_title":"En nombre de otro","premiere":"2026-12-11"}
        store=N(get_films_by_ids=AsyncMock(return_value={a:{"title":"Proxies","year":2026},b:{"title":"En Nombre De Otro","year":2026}}),film_files=AsyncMock(return_value=[N(ext="MKV")]))
        with patch("movie_cards.MovieCards",return_value=N(rows={},get=lambda *a:None)):
            await reconcile(store,{"movies":[row]})
        self.assertTrue(row["available"])
        self.assertIsNone(row["fid"])
