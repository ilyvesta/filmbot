import unittest
import struct
import zlib
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace as N
from chromatic_api import normalize_barcode, Cinechroma
from chromatic_game import choose_challenge, ordered_options, score, render_png, streak, week_start, round_key, next_round, win_streak

def raw(i):
    return {"imdbId":f"tt{i:07}","tmdbId":i,"title":f"Film {i}","year":2000+i%20,
            "barcode":{"colours":[f"#{(j*13077+i*355010)%16777216:06x}" for j in range(240)]}}

class ChromaticTests(unittest.TestCase):
    def test_validate(self):
        r=raw(1)
        self.assertEqual(len(normalize_barcode(r)["colors"]),240)
        r["barcode"]["colours"][0]=None
        self.assertEqual(normalize_barcode(r)["colors"][0],r["barcode"]["colours"][1])
        r["barcode"]["colours"][:20]=[None]*20
        self.assertIsNone(normalize_barcode(r))
        r=raw(2);r["tmdbId"]=True
        self.assertIsNone(normalize_barcode(r))

    def test_list_validation_and_pagination(self):
        api=Cinechroma("test")
        with patch.object(api,"_get",side_effect=[{"films":[raw(1)],"next":"ignored"},{"films":[raw(2)],"next":None}]) as get:
            self.assertEqual(len(api.list_films(updated_since="2026-12-01")),2)
            self.assertEqual(get.call_args.args[1]["page"],2)
            self.assertEqual(get.call_args.args[1]["updatedSince"],"2026-12-01")
        with self.assertRaises(ValueError):api.batch(["https://example.com/"])
        self.assertEqual(api.requests,0)

    def test_challenge_repeat_and_scoring(self):
        data=[normalize_barcode(raw(i)) for i in range(1,30)]
        day="2026-12-28"
        c=choose_challenge(day,data)
        self.assertEqual(c,choose_challenge(day,data))
        self.assertEqual(len({x["imdb"] for x in c["options"]}),4)
        self.assertNotEqual(c["answer"],choose_challenge("2026-12-29",data,[c["answer"]])["answer"])
        self.assertEqual(len({tuple(f["imdb"] for f in ordered_options(c,i)) for i in range(1,12)})>1,True)
        opts=ordered_options(c,12)
        idx=next(i for i,f in enumerate(opts) if f["imdb"]==c["answer"])
        self.assertEqual(score(c,12,idx),(c["answer"],100))
        self.assertEqual(score(c,12,(idx+1)%4)[1],0)
        with self.assertRaises(ValueError):score(c,12,4)

    def test_same_title_excluded(self):
        data=[normalize_barcode(raw(i)) for i in range(1,15)]
        data[1]["title"]=data[0]["title"]
        c=choose_challenge("2026-12-28",data)
        self.assertEqual(len({f["title"] for f in c["options"]}),4)

    def test_png(self):
        data=normalize_barcode(raw(1))
        png=render_png(data["colors"])
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II",png[16:24]),(960,192))
        self.assertNotIn(b"Film 1",png)
        self.assertLess(len(png),100000)
        self.assertEqual(png,render_png(data["colors"]))

    def test_streak_and_week(self):
        self.assertEqual(streak(["2026-12-26","2026-12-27"],"2026-12-28"),2)
        self.assertEqual(streak(["2026-12-26","2026-12-28"],"2026-12-28"),1)
        self.assertEqual(week_start("2026-12-30"),"2026-12-28")

    def test_rounds_and_streak(self):
        day="2026-12-28"
        self.assertEqual(round_key(day,1),day)
        self.assertEqual(round_key(day,3),day+":3")
        self.assertEqual(next_round([{"round":1}]),2)
        self.assertIsNone(next_round([{},{"round":2},{"round":3}]))
        self.assertEqual(win_streak([{"day":day,"round":1,"points":0},{"day":day,"round":2,"points":100}],day),1)
        self.assertEqual(win_streak([{"day":day,"points":0}],day),0)

    def test_default_disabled(self):
        import chromatic_runtime as rt
        with patch.dict("os.environ",{},clear=True):
            self.assertIsNone(rt.register(N(),N()))
        with patch.dict("os.environ",{"CINECHROMA_API_KEY":"secret"},clear=True):
            self.assertFalse(rt.enabled())
        with patch.dict("os.environ",{"CINECHROMA_API_KEY":"secret","CHROMATIC_ENABLED":"yes"},clear=True):
            self.assertTrue(rt.enabled())

    def test_private_pilot(self):
        import chromatic_runtime as rt
        ctx=N(cfg=N(admins={7}),banned={9})
        with patch.dict("os.environ",{},clear=True):
            self.assertTrue(rt.allowed(ctx,7))
            self.assertFalse(rt.allowed(ctx,8))
            self.assertFalse(rt.allowed(ctx,9))
        with patch.dict("os.environ",{"CHROMATIC_PUBLIC":"yes"},clear=True):
            self.assertTrue(rt.allowed(ctx,8))
            self.assertFalse(rt.allowed(ctx,9))

if __name__=="__main__":unittest.main()
