import unittest
from types import SimpleNamespace as N
from unittest.mock import AsyncMock,Mock,patch
from ctx import Session
from store import FileRec,DEFAULTS
from handlers import run_search,_poster_meta,_apply_requested_quality
from ui import Btn

class HandlerFlows(unittest.IsolatedAsyncioTestCase):
    def ctx(self,res):
        counts={}
        def add(k,n=1):counts[k]=counts.get(k,0)+n
        return N(index=N(search=lambda *a:res),stats=N(add=add),count_search=lambda uid:None,
                 store=N(add_miss=AsyncMock()),settings=AsyncMock(return_value=dict(DEFAULTS,group_miss_mode="smart")),
                 cards=N(get=lambda *a:{"tmdb":7,"poster":"/p.jpg"}),compact_cards=AsyncMock(return_value=False),
                 watch=lambda *a:None,observe=Mock(),counts=counts)
    async def test_real_group_miss_dispatch(self):
        ctx=self.ctx(N(kind="none",query="unknown",hits=[]))
        sent=N(chat=N(id=-1),id=2,photo=None)
        show=AsyncMock(return_value=sent)
        with patch("handlers._track",AsyncMock()) as track:
            await run_search(ctx,show,1,"thank you for your help",True)
            show.assert_not_awaited()
            ctx.store.add_miss.assert_not_awaited()
            await run_search(ctx,show,1,"Unknown Movie 2024",True)
            show.assert_awaited_once()
            track.assert_awaited_once()
            self.assertTrue(any(b.data=="rq" or (b.data or "").startswith("rq:") for row in show.await_args.args[1] for b in row))
        self.assertEqual(ctx.counts["group_ignored_miss"],1)
        self.assertEqual(ctx.counts["miss_group"],1)
        self.assertEqual(ctx.observe.call_count,2)
    async def test_independent_group_artwork(self):
        ctx=self.ctx(None)
        settings=dict(DEFAULTS,group_metadata_enabled=False,private_image_style="banner")
        ctx.settings.return_value=settings
        s=Session(1,"Example","match",[]);s.film=("id","Example",2025)
        self.assertIsNotNone(await _poster_meta(ctx,s))
        s.group=True
        self.assertIsNone(await _poster_meta(ctx,s))
        settings.update(group_metadata_enabled=True,group_image_style="text")
        self.assertIsNone(await _poster_meta(ctx,s))
        settings["group_image_style"]="poster"
        self.assertEqual((await _poster_meta(ctx,s))["_style"],"poster")
    async def test_resolution_filter_does_not_mutate_source(self):
        ctx=self.ctx(None)
        rows=[FileRec("a","f",-1,1,res="720p"),FileRec("b","f",-1,2,res="2160p")]
        s=Session(1,"Example","match",[]);s.variants=rows;s.requested_quality="2160p"
        _apply_requested_quality(ctx,s)
        self.assertEqual([v.uid for v in s.variants],["b"])
        self.assertEqual(len(rows),2)
        s.variants=rows;s.requested_quality="480p"
        _apply_requested_quality(ctx,s)
        self.assertTrue(s.quality_missing)
        self.assertEqual(len(s.variants),2)

    async def test_optional_search_reactions(self):
        from search_experience import result,_recent
        _recent.clear()
        counts={}
        def add(k,n=1):counts[k]=counts.get(k,0)+n
        settings={"group_reactions":True,"private_reactions":True}
        ctx=N(stats=N(add=add),settings=AsyncMock(return_value=settings))
        for group,found,expected in ((True,True,"👍"),(True,False,"👀"),(False,True,"👍"),(False,False,None)):
            message=N(chat=N(id=-5 if group else 5),id=len(_recent)+1,react=AsyncMock(return_value=True))
            show=N(source_message=message,movie_message=message)
            sent=N(photo=None)
            await result(ctx,show,sent,group,found)
            if expected:
                message.react.assert_awaited_once_with(expected)
                await result(ctx,show,sent,group,found)
                self.assertEqual(message.react.await_count,1)
            else:message.react.assert_not_awaited()
        settings["group_reactions"]=False
        msg=N(chat=N(id=-9),id=90,react=AsyncMock())
        await result(ctx,N(source_message=msg),N(photo=None),True,True)
        msg.react.assert_not_awaited()
        self.assertEqual(counts["reaction_sent"],3)
        _recent.clear()

    async def test_film_banner_stays_on_version_and_quality_views(self):
        from handlers import _render_session
        s=Session(1,"Example","match",[])
        s.film=("fid","Example",2025);s.poster_fid="fid";s.poster_attempted="fid"
        msg=N(chat=N(id=-1,type="supergroup"),id=22,photo=N(file_id="cached"),caption="Film",edit_caption=AsyncMock(),edit_media=AsyncMock(),delete=AsyncMock(),reply_text=AsyncMock())
        msg.edit_caption.return_value=msg
        ctx=N()
        with patch("handlers._poster_meta",AsyncMock(return_value={"poster":"/b.jpg"})):
            for data in ("s:0","v:1","qa:all","qa:req","v:0"):
                sent=await _render_session(ctx,msg,s,"Film versions",[[Btn("Action",data)]])
                self.assertEqual(sent.id,22)
        self.assertEqual(msg.edit_caption.await_count,5)
        msg.delete.assert_not_awaited()
        msg.reply_text.assert_not_awaited()
        msg.edit_media.assert_not_awaited()

    async def test_home_removes_recent_activity_without_removing_watchlist(self):
        from ui import home_screen
        _,rows=home_screen(DEFAULTS,"User",2)
        actions=[b.data for row in rows for b in row]
        self.assertNotIn("home:recent",actions)
        self.assertIn("ml",actions)
        self.assertIn("home:new",actions)
