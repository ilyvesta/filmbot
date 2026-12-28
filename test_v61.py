import unittest
from film_repair import targeted_rows, targeted_action
class Targeted(unittest.TestCase):
    def test_frozen_registry(self):
        rows=targeted_rows("targeted")
        self.assertEqual(len(rows),587)
        self.assertEqual(len(targeted_rows("timestamps")),135)
        self.assertEqual(len(targeted_rows("aliases")),358)
        self.assertEqual(len(targeted_rows("promos")),94)
        for r in rows:
            s={"_id":r["source"],"t":r["source_title"],"y":r["source_year"]}
            d={"_id":r["uid"],"f":r["source"],"n":r["name"],"x":r["ext"],"cap":r["caption"],"c":r["channel"],"m":r["message"],"z":r["size"]}
            self.assertEqual(targeted_action(s,d,r)["target"],r["target"])
            self.assertIsNone(targeted_action(s,dict(d,n="changed.mkv"),r))
            self.assertIsNone(targeted_action(dict(s,locked=True),d,r))
            self.assertIsNone(targeted_action(s,dict(d,c=0),r))


import asyncio
import copy
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from movie_cards import MovieCards,metadata_lines,MAX_CARDS
from store import FileRec,DEFAULTS,MemoryStore
from ctx import Ctx,Session
from index import FilmIndex
import ui

CARD={"title":"Before Sunrise","year":1995,"tmdb":76,"poster":"/valid.jpg","rating":8.0,"votes":100,"runtime":101,"genres":["Romance","Drama"],"overview":"A <story> & more."}
FID="1929249031"

class Cards(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        path=Path(self.tmp.name)/"seed.json"
        path.write_text(json.dumps({FID:CARD}))
        self.cards=MovieCards(path)
    def tearDown(self): self.tmp.cleanup()
    async def test_strict_identity_and_file_reference_reuse(self):
        self.assertEqual(self.cards.get(FID,"Before Sunrise",1995),CARD)
        self.assertIsNone(self.cards.get(FID,"Before Sunset",1995))
        self.assertIsNone(self.cards.get(FID,"Before Sunrise",2004))
        send=AsyncMock(return_value=SimpleNamespace(photo=SimpleNamespace(file_id="telegram-image")))
        await self.cards.photo(FID,CARD,send,"text",None)
        self.assertTrue(send.call_args.args[0].startswith("https://image.tmdb.org/t/p/w342/"))
        await self.cards.photo(FID,CARD,send,"text",None)
        self.assertEqual(send.call_args.args[0],"telegram-image")
        self.assertEqual(self.cards.hits,1)
    async def test_failure_and_busy_fallback(self):
        send=AsyncMock(side_effect=RuntimeError("unavailable"))
        self.assertIsNone(await self.cards.photo(FID,CARD,send,"text",None))
        self.assertIsNone(await self.cards.photo(FID,CARD,send,"text",None))
        self.assertEqual(send.await_count,1)
        other=AsyncMock()
        async with self.cards.lock:
            self.assertIsNone(await self.cards.photo("other",CARD,other,"text",None))
        other.assert_not_awaited()
    async def test_ui_file_buttons_unchanged(self):
        v=[FileRec("a",FID,-1,1,1024,res="720p",codec="x264",ext="MKV")]
        plain,old=ui.film_screen("Before Sunrise",1995,v,0,False,fid=FID,watch=False)
        rich,new=ui.film_screen("Before Sunrise",1995,v,0,False,fid=FID,watch=False,metadata=CARD)
        self.assertEqual(old[0],new[0]); self.assertEqual(new[0][0].data,"s:0")
        self.assertEqual(old,new)
        self.assertFalse(any("Share" in b.text or "Missing version" in b.text for row in new for b in row))
        self.assertNotIn("Film ID",rich); self.assertIn("101 min",rich); self.assertIn("&lt;story&gt; &amp;",rich)
        self.assertIn("Film ID",ui.film_screen("Before Sunrise",1995,v,0,False,is_admin=True,fid=FID)[0])
        self.assertNotIn("Tap a version to receive it.",rich)
    async def test_home_links_and_preferences(self):
        text,rows=ui.home_screen(DEFAULTS,"A",10,"FilmBot")
        buttons=[b for row in rows for b in row]
        self.assertIn("home:pop",[b.data for b in buttons])
        self.assertIn("https://t.me/FilmBot?startgroup=true",[b.url for b in buttons])
        self.assertIn("dn:wall",[b.data for b in buttons])
        ctx=Ctx(SimpleNamespace(admins=set()),MemoryStore(),FilmIndex())
        self.assertFalse(await ctx.compact_cards(1))
        await ctx.set_compact_cards(1,True)
        self.assertTrue(await ctx.compact_cards(1))
        self.assertTrue((await ctx.store.get_user(1))["compact_cards"])
    async def test_seed_bound(self):
        cards=MovieCards()
        self.assertGreaterEqual(len(cards.rows),1000)
        self.assertLessEqual(len(cards.rows),MAX_CARDS)
        self.assertEqual(MAX_CARDS,5000)
        self.assertEqual(len({v['tmdb'] for v in cards.rows.values()}),len(cards.rows))
        self.assertEqual(len(set(cards.rows)),len(cards.rows))

class TargetedFlow(unittest.IsolatedAsyncioTestCase):
    async def test_preview_and_apply_only_frozen_files(self):
        import film_repair as repair
        from test_film_repair_v6 import ScanColl,film,file
        import sys
        s=film("Avengers 2",2015,n=2); dest=film("Avengers Age of Ultron",2015)
        a=file("a",s,"Avengers.2.2015.mkv"); unrelated=file("b",s,"unknown.mkv")
        targetfile=file("c",dest,"Avengers.Age.of.Ultron.2015.mkv")
        r={"uid":"a","source":s["_id"],"source_title":s["t"],"source_year":s["y"],"target":dest["_id"],"title":dest["t"],"year":2015,"name":a["n"],"ext":a["x"],"caption":"","channel":a["c"],"message":a["m"],"size":a["z"],"kind":"aliases"}
        db=SimpleNamespace(films=ScanColl([s,dest]),files=ScanColl([a,unrelated,targetfile]),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),index=FilmIndex(),catalogue_lock=asyncio.Lock(),variant_cache=SimpleNamespace(invalidate=lambda _:None),filmrepair_stop=False)
        with patch.object(repair,"targeted_rows",return_value=[r]),patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview_targeted(ctx,{},{},"aliases")
            self.assertEqual((plan["proposed"],plan["group_count"]),(1,1))
            self.assertEqual(db.files.rows["a"]["f"],s["_id"])
            plan["status"]="applying"; await repair.checkpoint(db,plan)
            await repair.run_apply(ctx,None,plan,{},None)
            self.assertEqual((plan["status"],plan["applied"]),("complete",1))
            self.assertEqual(db.files.rows["a"]["f"],dest["_id"])
            self.assertEqual(db.files.rows["b"]["f"],s["_id"])
            self.assertEqual(db.films.rows[s["_id"]]["n"],1)
            self.assertEqual(db.films.rows[dest["_id"]]["n"],2)
