import unittest,time
from types import SimpleNamespace as N
from unittest.mock import AsyncMock,patch
from artwork import image_url,image_style
from near_duplicates import visible
from search_experience import result,report,query_attributes,mark_conversion,_recent

class ArtworkAndDuplicates(unittest.TestCase):
    def test_verified_backdrop_and_fallback(self):
        meta={"tmdb":7,"poster":"/p.jpg"}
        with patch("artwork.registry",return_value={"a":{"tmdb":7,"backdrop":"/b.jpg"},"b":{"tmdb":8,"backdrop":"/wrong.jpg"}}):
            self.assertTrue(image_url("a",meta).endswith("/w780/b.jpg"))
            self.assertTrue(image_url("b",meta).endswith("/w500/p.jpg"))
            self.assertTrue(image_url("a",meta,"poster").endswith("/w500/p.jpg"))
            self.assertIsNone(image_url("a",meta,"text"))
        self.assertEqual(image_style({"group_image_style":"text","private_image_style":"banner"},True),"text")
        self.assertEqual(image_style({"group_image_style":"text","private_image_style":"banner"}),"banner")
    def test_conservative_reversible_movie_filter(self):
        name="Moana.2026.720p.10bit.BluRay.6CH.x265.HEVC-PSA.mkv"
        def rec(uid,size,**kw):
            d=dict(uid=uid,film="film",size=size,name=name,res="720p",codec="x265",src="BluRay",ext="MKV",langs=("English",),tags=(),caption="")
            d.update(kw);return N(**d)
        a=rec("a",1292442685)
        b=rec("b",1292937960)
        c=rec("c",1292937960,langs=("French",))
        d=rec("d",1292937960,codec="x264")
        rows=[a,b,c,d];kept,n=visible(rows)
        self.assertEqual(n,1);self.assertEqual([r.uid for r in kept],["a","c","d"])
        self.assertEqual(len(rows),4)
    def test_trinity_preferred_caption_and_episode_guard(self):
        name="Trinity.2026.S01E07.Bigger.Than.Countries.720p.NF.WEB-DL.mkv"
        cap=name[:-4]+".x265.10Bit-Pahe.in.mkv"
        def rec(uid,size,episodes=(7,),**kw):
            d=dict(uid=uid,sid="show",year=2026,kind="episode",season=1,episodes=episodes,absolute=False,part=None,size=size,name=name,caption=cap,resolution="720p",codec="x265",source="WEB-DL",ext="mkv",languages=(),tags=())
            d.update(kw);return N(**d)
        a=rec("a",223894897);b=rec("b",224355303)
        c=rec("c",224355303,episodes=(8,));d=rec("d",224355303,adopted=True)
        kept,n=visible([a,b,c,d])
        self.assertEqual(n,1);self.assertEqual([r.uid for r in kept],["a","c","d"])
    def test_no_transitive_merge(self):
        name="Movie.2026.720p.x265-PSA.mkv"
        rows=[N(uid=str(i),film="f",name=name,caption="",size=100000000+i*400000,res="720p",codec="x265",src="WEBRip",ext="mkv",tags=(),langs=()) for i in range(3)]
        kept,n=visible(rows)
        self.assertEqual(n,1);self.assertEqual(len(kept),2)

class ExperienceTests(unittest.IsolatedAsyncioTestCase):
    async def test_reaction_is_optional_and_nonfatal(self):
        _recent.clear()
        counts={}
        def add(k,n=1):counts[k]=counts.get(k,0)+n
        settings={"group_reactions":True}
        ctx=N(stats=N(add=add),settings=AsyncMock(return_value=settings))
        msg=N(chat=N(id=-10),id=4,react=AsyncMock())
        show=N(source_message=msg)
        await result(ctx,show,N(photo=None),True,False,time.monotonic(),True)
        msg.react.assert_awaited_once_with("👀")
        await result(ctx,show,N(photo=None),True,False)
        msg.react.assert_awaited_once()
        msg.id=5;msg.react.side_effect=RuntimeError("not allowed")
        await result(ctx,show,N(photo=None),True,True)
        self.assertEqual(counts["reaction_failed"],1)
        self.assertEqual(counts["image_fallback"],1)
        settings["group_reactions"]=False
        msg.id=6
        await result(ctx,show,N(photo=None),True,True)
        self.assertEqual(msg.react.await_count,2)
        query_attributes(ctx,"Example Hindi dubbed")
        self.assertEqual(counts["search_language"],1)
        self.assertIn("Mean result latency", " ".join(report(counts)))

    def test_conversion_counts_first_delivery_only(self):
        counts={}
        def add(k,n=1):counts[k]=counts.get(k,0)+n
        ctx=N(stats=N(add=add))
        state={"research_result":True}
        mark_conversion(ctx,state,True)
        mark_conversion(ctx,state,True)
        mark_conversion(ctx,{"origin":"discover"},True)
        self.assertEqual(counts,{"converted_group":1})
        session=N(research_result=True)
        mark_conversion(ctx,session,False)
        mark_conversion(ctx,session,False)
        self.assertEqual(counts,{"converted_group":1,"converted_private":1})
