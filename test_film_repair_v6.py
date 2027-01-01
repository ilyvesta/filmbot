"""Offline parser, identity, repair and restart regressions; no Atlas/Telegram access."""
import copy
import re
from types import SimpleNamespace
import unittest

from parse import parse_filename, parse_best, is_junk
from normalize import normalize
from index import FilmIndex, film_id
from film_identity import source_digest, validate_manifest, exact_tmdb_match, verified_source
from film_repair import proposed_move, redirect_destination, apply_move, retire, checkpoint, STATE

def fid(t,y): return film_id(normalize(t),y)
def film(t,y,n=1,**kw):
    return {"_id":fid(t,y),"t":t,"y":y,"n":n,"h":0,"a":[],"ts":123,**kw}
def file(uid,src,name,**kw):
    return {"_id":uid,"f":src["_id"],"n":name,"x":"MKV","z":123,"c":-1,"m":1,**kw}

class V6Parser(unittest.TestCase):
    def test_audited_handles(self):
        for raw,title,y in [
            ("_@mkv_blasters_Aavasavyuham_2022_TRUE_WEB_DL_720p_HQ_AVC_AAC_2_0.mkv","Aavasavyuham",2022),
            ("_@MCArchives_Pagglait_2021_Hindi_720p_HD_AVC_UNTOUCHED.mkv","Pagglait",2021),
            ("@CK_Jude.[ 1996 ].720p.HDRip.mkv","Jude",1996),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),y))
    def test_unknown_handle_not_silently_removed(self):
        p=parse_filename("@Some_Unknown_Movie_Title_2021_720p.mkv")
        self.assertNotEqual(normalize(p.title),"movie title")
    def test_movie_numbers(self):
        self.assertFalse(is_junk("Movie 43"))
        self.assertTrue(is_junk("Movie 123"))
    def test_caption_preserves_series(self):
        self.assertEqual(parse_best("S01E01.1080p.mkv","Film Title (2020)").kind,"series")

class Identity(unittest.TestCase):
    def setUp(self):
        self.source=film("Tenet",None)
        self.target=film("Tenet",2020)
        self.files=[file("a",self.source,"Tenet.2020.1080p.mkv")]
        self.target_files=[file("b",self.target,"Tenet.2020.720p.mkv")]
        self.row={"source":self.source["_id"],"target":self.target["_id"],"title":"Tenet","year":2020,
                  "tmdb_id":577922,"source_count":1,"source_digest":source_digest(self.files),
                  "evidence":"unique_exact_tmdb_title_year_and_all_source_filenames","verified":True}
    def test_manifest(self):
        self.assertEqual(validate_manifest({"schema":1,"mappings":[self.row]})[self.source["_id"]],self.row)
        for changed in [{"verified":False},{"target":"aaaaaaaaaa"},{"tmdb_id":0},{"year":None}]:
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                validate_manifest({"schema":1,"mappings":[dict(self.row,**changed)]})
    def test_proof(self):
        self.assertTrue(verified_source(self.row,self.source,self.target,self.files,self.target_files))
        self.assertFalse(verified_source(self.row,dict(self.source,locked=True),self.target,self.files,self.target_files))
        self.assertFalse(verified_source(self.row,self.source,self.target,[dict(self.files[0],n="Tenet.mkv")],self.target_files))
        self.assertFalse(verified_source(self.row,self.source,self.target,[dict(self.files[0],cap="changed")],self.target_files))
    def test_tmdb_competing_productions(self):
        first={"id":1,"title":"King Kong","release_date":"2005-01-01"}
        second={"id":2,"title":"King Kong","release_date":"1933-01-01"}
        self.assertEqual(exact_tmdb_match("King Kong",2005,[first]),first)
        self.assertIsNone(exact_tmdb_match("King Kong",2005,[first,second]))
        self.assertIsNone(exact_tmdb_match("King Kong",1933,[first]))
    def test_no_unverified_yearless_merge(self):
        a,reason=proposed_move(self.source,self.files[0],{})
        self.assertIsNone(reason)
        self.assertTrue(a["require_existing"])
        self.assertEqual(a["target"],self.target["_id"])
        a,reason=proposed_move(self.source,dict(self.files[0],n="Tenet.mkv"),{})
        self.assertIsNone(a)
        self.assertEqual(reason,"same_identity")
        a,reason=proposed_move(self.source,self.files[0],{},self.row)
        self.assertIsNone(reason)
        self.assertEqual(a["target"],self.target["_id"])

class RepairPolicy(unittest.TestCase):
    def test_new_prefix_caption_must_independently_agree(self):
        from film_repair import proposed_prefix_move
        source=film("Cine Beacon Joseph",2018)
        d=file("a",source,"@Cine_Beacon.Joseph.2018.Malayalam.DVDRip.885MB.mkv",cap="Movie: Joseph (2018)\nQuality: DVDRip")
        a,why=proposed_prefix_move(source,d,{})
        self.assertIsNone(why);self.assertEqual(a["target"],fid("Joseph",2018))
        for cap in ("🎬 **Movie: Joseph (2018)**\nQuality: DVDRip","Movie: Joseph\nYear: 2018\n@Cine_Beacon"):
            self.assertIsNotNone(proposed_prefix_move(source,dict(d,cap=cap),{})[0],cap)
        for cap in ("Joseph\nYear: 2019","Joseph (2019)","Another Film (2018)","Quality: DVDRip","Joseph (2018)\nAnother Film (2018)"):
            self.assertIsNone(proposed_prefix_move(source,dict(d,cap=cap),{})[0],cap)
        self.assertIsNone(proposed_prefix_move(film("Cine Beacon Joseph",2018,locked=True),d,{})[0])
        old=film("BM Links Joseph",2018)
        self.assertIsNone(proposed_prefix_move(old,file("a",old,"@BM_Links.Joseph.2018.720p.mkv",cap="Joseph (2018)"),{})[0])

    def test_hurt_locker_explicit_2009_alias_with_caption_requires_existing_video(self):
        from film_repair import proposed_prefix_move
        s=film("| The Hurt Locker",2009,n=2)
        d=file("a",s,"| The Hurt Locker (2009) 480p [Hindi+English] BluRay.mkv",cap="The Hurt Locker (2009)")
        a,why=proposed_prefix_move(s,d,{})
        self.assertIsNone(why)
        self.assertEqual(a["target"],fid("The Hurt Locker",2008))
        self.assertTrue(a["require_video_evidence"])
        self.assertIsNone(proposed_prefix_move(s,dict(d,cap="Different Film (2009)"),{})[0])
        self.assertIsNone(proposed_prefix_move(s,dict(d,n="The Hurt Locker 2010 720p.mkv"),{})[0])
        self.assertIsNone(proposed_prefix_move(dict(s,locked=True),d,{})[0])
        other=film("Unrelated Film",2009)
        self.assertIsNone(proposed_prefix_move(other,file("b",other,"Unrelated Film 2009 720p.mkv"),{})[0])

    def test_hurt_locker_film_pok_compound_caption(self):
        from film_repair import proposed_prefix_move,HURT_SOURCE_IDS
        s=film("Film pok The Hurt Locker",2008)
        d=file("a",s,"Film_pok.The.Hurt.Locker.2008.720p.BluRay.mp4",cap="[HM].Film_pok.The.Hurt.Locker.2008.720p.BluRay.mp4")
        a,why=proposed_prefix_move(s,d,{})
        self.assertIsNone(why);self.assertEqual(a["target"],fid("The Hurt Locker",2008))
        self.assertIn(s["_id"],HURT_SOURCE_IDS)
        self.assertNotIn(fid("The Hurt Locker",2008),HURT_SOURCE_IDS)
        self.assertEqual(len(HURT_SOURCE_IDS),4)
        self.assertIsNone(proposed_prefix_move(s,dict(d,cap="[HM].Film_pok.Different.Film.2008.720p.mp4"),{})[0])

    def test_promo_and_safe_redirect(self):
        s=film("@WMR Annabelle",2014)
        f=file("a",s,"@WMR_Annabelle_2014_720p.mkv")
        a,reason=proposed_move(s,f,{})
        self.assertIsNone(reason)
        self.assertEqual(a["target"],fid("Annabelle",2014))
        self.assertEqual(redirect_destination(s,[f],[a],None,[]),a["target"])
    def test_technical_and_series(self):
        s=film("720p",None)
        f=file("a",s,"@IM_Lockup_2020_Tamil_720p.mkv")
        a,reason=proposed_move(s,f,{})
        self.assertIsNone(reason)
        self.assertEqual(a["target"],fid("Lockup",2020))
        self.assertIsNone(redirect_destination(s,[f],[a],None,[]))
        for name in ["@HEVC_Moviesz_The_Mandalorian_S01E06._1080p_HEVC.mkv",
                     "@Unknown_Handle_Tenet_2020_720p.mkv","@CC_x265.2160p.10bit.HDR.PSA.part11.rar",
                     "720p.mkv","Tenet.mkv"]:
            with self.subTest(name=name):
                self.assertIsNone(proposed_move(s,file("b",s,name),{})[0])
    def test_multipart_exact_base_and_dated_evidence(self):
        from film_repair import proposed_multipart_move
        s=film("Joker Dolby Vision Raider10 part01",None)
        d=file("a",s,"Joker - Dolby Vision - Raider10.part01.rar",x="RAR")
        a,why=proposed_multipart_move(s,d,{})
        self.assertIsNone(why)
        self.assertEqual(a["target"],fid("Joker Dolby Vision Raider10",None))
        self.assertFalse(a["require_existing"])
        for v in (dict(d,n="Joker - Dolby Vision - Raider10.part02.rar"),dict(d,cap="Other film"),dict(d,n="Joker.part01.mkv"),dict(d,x="MKV"),dict(d,n="Other.part01.rar")):
            self.assertIsNone(proposed_multipart_move(s,v,{})[0])
        self.assertIsNone(proposed_multipart_move(dict(s,locked=True),d,{})[0])
        s=film("The-Godfather-Part-Iii-1990-Phonofilm Part2",None)
        d=file("b",s,"the-godfather-part-iii-1990-phonofilm.part2.rar",x="RAR")
        a,why=proposed_multipart_move(s,d,{})
        self.assertIsNone(why)
        self.assertEqual(a["target"],fid("The Godfather Part III",1990))
        self.assertTrue(a["require_existing"])
        self.assertTrue(a["require_video_evidence"])

    def test_conflicting_year_caption(self):
        s=film("@WMR Annabelle",2014)
        self.assertIsNone(proposed_move(s,file("a",s,"@WMR_Annabelle_2017_720p.mkv"),{})[0])
        self.assertIsNone(proposed_move(s,file("a",s,"@WMR_Annabelle_2014_720p.mkv",cap="Other Film (2014)"),{})[0])
    def test_redirect_live_identity_wins_and_cycles_fail(self):
        idx=FilmIndex()
        a=fid("Tenet",None); b=fid("Tenet",2020)
        idx.add_films([("Tenet",2020,3,0,(),b)])
        idx.add_redirect(a,b)
        self.assertEqual(idx.get(a).id,b)
        idx.add_films([("Tenet",None,1,0,(),a)])
        self.assertEqual(idx.get(a).id,a)
        idx.remove_film(a); idx.remove_film(b); idx.add_redirect(b,a)
        self.assertIsNone(idx.get(a))

class Coll:
    """Minimal fake of the exact single-document Mongo operations used by repair."""
    def __init__(self,rows=()):
        self.rows={x["_id"]:copy.deepcopy(x) for x in rows}
    def matches(self,d,q):
        return all((d.get(k)!=v["$ne"] if isinstance(v,dict) and "$ne" in v else d.get(k)==v)
                   for k,v in q.items())
    async def find_one(self,q,projection=None):
        return next((copy.deepcopy(d) for d in self.rows.values() if self.matches(d,q)),None)
    async def count_documents(self,q):
        return sum(self.matches(d,q) for d in self.rows.values())
    async def update_one(self,q,update,upsert=False):
        for d in self.rows.values():
            if self.matches(d,q):
                d.update(copy.deepcopy(update.get("$set",{})))
                return SimpleNamespace(matched_count=1)
        if upsert:
            d={"_id":q["_id"],**copy.deepcopy(update.get("$setOnInsert",{})),**copy.deepcopy(update.get("$set",{}))}
            self.rows[d["_id"]]=d
        return SimpleNamespace(matched_count=0)
    async def delete_one(self,q):
        d=await self.find_one(q)
        if d: del self.rows[d["_id"]]

class Journal(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s=film("@WMR Annabelle",2014)
        self.f=file("a",self.s,"@WMR_Annabelle_2014_720p.mkv")
        self.a,_=proposed_move(self.s,self.f,{})
        self.g={"source":{"_id":self.s["_id"],"t":self.s["t"],"y":self.s["y"]},
                "actions":[self.a],"all_files":True,"redirect":self.a["target"]}
        self.db=SimpleNamespace(files=Coll([self.f]),films=Coll([self.s]),settings=Coll())
        idx=FilmIndex(); idx.add_films([(self.s["t"],self.s["y"],1,0,(),self.s["_id"])])
        self.ctx=SimpleNamespace(store=SimpleNamespace(db=self.db),index=idx,
                                 variant_cache=SimpleNamespace(invalidate=lambda _:None))
    async def test_move_and_recover_after_file_write(self):
        self.assertTrue(await apply_move(self.ctx,self.g,self.a,False))
        self.assertEqual((await self.db.films.find_one({"_id":self.a["target"]}))["n"],1)
        self.assertEqual((await self.db.films.find_one({"_id":self.s["_id"]}))["n"],0)
        self.assertTrue(await apply_move(self.ctx,self.g,self.a,True))
        self.assertEqual((await self.db.films.find_one({"_id":self.a["target"]}))["n"],1)
        self.assertEqual((await self.db.files.find_one({"_id":"a"}))["m"],1)
        await retire(self.ctx,self.g); await retire(self.ctx,self.g)
        self.assertIsNone(await self.db.films.find_one({"_id":self.s["_id"]}))
        self.assertEqual(self.ctx.index.get(self.s["_id"]).id,self.a["target"])
    async def test_stale_and_locked_targets_held(self):
        self.db.files.rows["a"]["n"]="Changed.2020.mkv"
        self.assertFalse(await apply_move(self.ctx,self.g,self.a,False))
        self.db.files.rows["a"]=copy.deepcopy(self.f)
        target=film("Annabelle",2014,0,locked=True)
        self.db.films.rows[target["_id"]]=target
        self.assertFalse(await apply_move(self.ctx,self.g,self.a,False))
        self.assertEqual(self.db.files.rows["a"]["f"],self.s["_id"])
    async def test_checkpoint_does_not_replace_preview(self):
        plan={"token":"test","status":"applying","pos":0,"item":0,"started":True,"pending":True,
              "group_applied":0,"applied":0,"held":0,"groups":[self.g]}
        self.db.settings.rows[STATE]={"_id":STATE,**copy.deepcopy(plan)}
        plan["item"]=1
        await checkpoint(self.db,plan)
        self.assertEqual(self.db.settings.rows[STATE]["groups"],[self.g])
        self.assertEqual(self.db.settings.rows[STATE]["item"],1)
        plan["token"]="different"
        with self.assertRaises(RuntimeError): await checkpoint(self.db,plan)


class Cursor:
    def __init__(self, rows): self.rows=rows
    def sort(self,k,d): self.rows.sort(key=lambda x:x[k],reverse=d<0); return self
    def limit(self,n): self.rows=self.rows[:n]; return self
    async def __aiter__(self):
        for row in self.rows: yield copy.deepcopy(row)

class ScanColl(Coll):
    def matches(self,d,q):
        for k,v in q.items():
            if isinstance(v,dict) and "$gt" in v:
                if not d.get(k) > v["$gt"] or ("$in" in v and d.get(k) not in v["$in"]): return False
            elif isinstance(v,dict) and "$regex" in v:
                if not re.search(v["$regex"],d.get(k) or "",re.I if "i" in v.get("$options","") else 0): return False
            elif isinstance(v,dict) and "$in" in v:
                if d.get(k) not in v["$in"]: return False
            elif not super().matches(d,{k:v}): return False
        return True
    def find(self,q,projection=None): return Cursor([d for d in self.rows.values() if self.matches(d,q)])
    async def replace_one(self,q,d,upsert=False): self.rows[q["_id"]]=copy.deepcopy(d)

class WholeScan(unittest.IsolatedAsyncioTestCase):
    async def test_scan_and_apply_across_pages(self):
        import asyncio, sys
        from unittest.mock import patch, AsyncMock
        import film_repair as repair
        sources=[film("@WMR Annabelle",2014),film("@CC Jumanji",1995),film("Tenet",2020),film("Annabelle",2014),film("Jumanji",1995)]
        files=[file("a",sources[0],"@WMR_Annabelle_2014_720p.mkv"),
               file("b",sources[1],"@CC_Jumanji_1995_720p.mkv"),
               file("c",sources[2],"Tenet.2020.720p.mkv"),file("d",sources[3],"Annabelle.2014.1080p.mkv"),file("e",sources[4],"Jumanji.1995.1080p.mkv")]
        db=SimpleNamespace(films=ScanColl(sources),files=ScanColl(files),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),index=FilmIndex(),catalogue_lock=asyncio.Lock(),
                            variant_cache=SimpleNamespace(invalidate=lambda _:None),filmrepair_stop=False)
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}), patch.object(repair,"PAGE_SIZE",1):
            plan=await repair.preview(ctx,None,{}, {},None)
            self.assertEqual((plan["checked"],plan["files"],plan["proposed"],plan["group_count"]),(5,5,2,2))
            self.assertEqual(plan["status"],"preview")
            self.assertEqual(db.files.rows,{f["_id"]:f for f in files})
            plan["status"]="applying"
            await repair.checkpoint(db,plan)
            ctx.filmrepair_stop=True
            await repair.run_apply(ctx,None,plan,{},None)
            self.assertEqual(plan["status"],"paused")
            ctx.filmrepair_stop=False
            plan=await repair.state(db)
            await repair.run_apply(ctx,None,plan,{},None)
            self.assertEqual((plan["status"],plan["applied"],plan["pos"]),("complete",2,2))
            self.assertEqual(db.files.rows["a"]["f"],fid("Annabelle",2014))
            self.assertEqual(db.files.rows["b"]["f"],fid("Jumanji",1995))
            self.assertEqual(db.files.rows["c"]["f"],sources[2]["_id"])
    async def test_all_strict_prefix_and_alias_no_general_fallback(self):
        import sys
        from unittest.mock import patch, AsyncMock
        import film_repair as repair
        good=film("GC The Hurt Locker",2008)
        alias=film("The Hurt Locker",2009)
        canon=film("The Hurt Locker",2008)
        mixed=film("GC Annabelle",2014,n=2)
        ann=film("Annabelle",2014)
        no_target=film("@WMR Tenet",2020)
        docs=[file("a",good,"GC_The.Hurt.Locker.2008.720p.mkv"),
              file("b",alias,"The.Hurt.Locker.2009.720p.mkv"),
              file("c",canon,"The.Hurt.Locker.2008.1080p.mkv"),
              file("d",mixed,"GC_Annabelle.2014.720p.mkv"),
              file("e",mixed,"GC_Annabelle.2014.1080p.mkv",cap="Other Film (2014)"),
              file("f",ann,"Annabelle.2014.720p.mkv"),
              file("g",no_target,"@WMR_Tenet_2020_720p.mkv")]
        db=SimpleNamespace(films=ScanColl([good,alias,canon,mixed,ann,no_target]),files=ScanColl(docs),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),filmrepair_stop=False)
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview(ctx,None,{}, {},None)
        self.assertEqual(plan["proposed"],2)
        for i in range(2):
            group=await repair.get_group(db,plan,i)
            self.assertEqual(group["redirect"],canon["_id"])
            self.assertTrue(group["actions"][0]["require_video_evidence"])
        self.assertEqual(db.files.rows,{d["_id"]:d for d in docs})

    async def test_all_splits_metadata_placeholder_but_never_redirects(self):
        import sys
        from unittest.mock import patch,AsyncMock
        import film_repair as repair
        bad=film("2001 Malayalam Subtitles",None,n=3)
        a=film("Amelie",2001); b=film("Lagaan",2001)
        raw="@WMR_Amelie.2001.Malayalam.Subtitles.srt"
        docs=[dict(file("a",bad,raw,cap="[HM]."+raw),x="SRT"),
              dict(file("b",bad,"@WMR_Lagaan.2001.Malayalam.Subtitles.srt"),x="SRT"),
              dict(file("c",bad,"@WMR_Samsara.2001.Malayalam.Subtitles.srt"),x="SRT"),
              file("d",a,"Amelie.2001.720p.mkv"),file("e",b,"Lagaan.2001.720p.mkv")]
        db=SimpleNamespace(films=ScanColl([bad,a,b]),files=ScanColl(docs),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),filmrepair_stop=False)
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview(ctx,None,{}, {},None)
        self.assertEqual(plan["proposed"],2)
        g=await repair.get_group(db,plan,0)
        self.assertEqual({a["target"] for a in g["actions"]},{a["_id"],b["_id"]})
        self.assertIsNone(g["redirect"])
        self.assertFalse(g["all_files"])
        self.assertEqual(db.files.rows,{d["_id"]:d for d in docs})

    async def test_multipart_scope_preview_and_apply(self):
        import asyncio,sys
        from unittest.mock import patch, AsyncMock
        import film_repair as repair
        one=film("Interstellar part01",None)
        two=film("Interstellar part02",None)
        dated=film("The-Godfather-1972-Phonofilm Part1",None)
        dest=film("The Godfather",1972)
        legitimate=film("Wake in Fright Part2",None)
        bad=film("Other-Title-2001-Phonofilm Part1",None)
        docs=[file("a",one,"Interstellar.part01.rar",x="RAR"),
              file("b",two,"Interstellar.part02.rar",x="RAR"),
              file("c",dated,"the-godfather-1972-phonofilm.part1.rar",x="RAR"),
              file("d",dest,"The.Godfather.1972.1080p.mkv"),
              file("e",legitimate,"Wake.in.Fright.Part2.mkv"),
              file("f",bad,"other-title-2001-phonofilm.part1.rar",x="RAR")]
        db=SimpleNamespace(films=ScanColl([one,two,dated,dest,legitimate,bad]),files=ScanColl(docs),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),index=FilmIndex(),catalogue_lock=asyncio.Lock(),
                            variant_cache=SimpleNamespace(invalidate=lambda _:None),filmrepair_stop=False)
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview(ctx,None,{}, {},None,scope=repair.MULTIPART_SCOPE)
            self.assertEqual((plan["proposed"],plan["checked"],plan["skips"]),(3,5,0))
            self.assertEqual(db.files.rows,{d["_id"]:d for d in docs})
            plan["status"]="applying"
            await repair.run_apply(ctx,None,plan,{},None)
        self.assertEqual((plan["applied"],plan["held"]),(3,0))
        self.assertEqual(db.files.rows["a"]["f"],fid("Interstellar",None))
        self.assertEqual(db.files.rows["b"]["f"],fid("Interstellar",None))
        self.assertEqual(db.files.rows["c"]["f"],dest["_id"])
        self.assertEqual(db.files.rows["e"]["f"],legitimate["_id"])
        self.assertEqual(db.files.rows["f"]["f"],bad["_id"])
        self.assertEqual(ctx.index.get(one["_id"]).id,fid("Interstellar",None))
        self.assertEqual(db.files.rows["a"]["n"],docs[0]["n"])

    async def test_consolidated_review_source_growth_and_destination_proof(self):
        import asyncio,sys
        from unittest.mock import patch,AsyncMock
        import film_repair as repair
        from catalogue_visibility import load_rules
        r=next(r for r in load_rules().values() if r["title"]=="Hello 2017720p")
        source=film(r["title"],r["year"])
        dest=film(r["target_title"],r["target_year"],10)
        f=file("original",source,"MLM_Hello_2017720p_Proper_HDRip_Tamil.mkv")
        destfiles=[file("canon"+str(i),dest,"Hello.2017.720p.mkv") for i in range(10)]
        cfg={"custom_promos":["mlm"]}
        db=SimpleNamespace(films=ScanColl([source,dest]),files=ScanColl([f,*destfiles]),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),index=FilmIndex(),catalogue_lock=asyncio.Lock(),
                            variant_cache=SimpleNamespace(invalidate=lambda _:None),filmrepair_stop=False)
        self.assertEqual(repair.proposed_reviewed_catalogue_move({**source,"n":2},f,r,cfg)[1],"reviewed_source_changed")
        self.assertEqual(repair.proposed_reviewed_catalogue_move(source,{**f,"cap":"Another Movie 2018"},r,cfg)[1],"reviewed_caption_disagrees")
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview(ctx,None,cfg,{},None,scope=repair.REVIEWED_SCOPE)
            self.assertEqual((plan["proposed"],plan["checked"],plan["skips"]),(1,1,0))
            self.assertEqual(db.files.rows["original"]["f"],source["_id"])
            group=await repair.get_group(db,plan,0)
            self.assertEqual(group["redirect"],dest["_id"])
            self.assertTrue(group["all_files"])
            db.films.rows[dest["_id"]]["n"]=9
            plan["status"]="applying"
            await repair.run_apply(ctx,None,plan,cfg,None)
            self.assertEqual((plan["applied"],plan["held"]),(0,1))
            self.assertEqual(db.files.rows["original"]["f"],source["_id"])

    async def test_scan_resume_from_persisted_cursor(self):
        import sys
        from unittest.mock import patch, AsyncMock
        import film_repair as repair
        sources=[film("@WMR Annabelle",2014),film("@CC Jumanji",1995),film("Annabelle",2014),film("Jumanji",1995)]
        files=[file("a",sources[0],"@WMR_Annabelle_2014_720p.mkv"),file("b",sources[1],"@CC_Jumanji_1995_720p.mkv"),file("d",sources[2],"Annabelle.2014.1080p.mkv"),file("e",sources[3],"Jumanji.1995.1080p.mkv")]
        db=SimpleNamespace(films=ScanColl(sources),files=ScanColl(files),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),filmrepair_stop=False)
        original=repair.plan_group
        async def stop_after_group(*args):
            await original(*args)
            ctx.filmrepair_stop=True
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}),patch.object(repair,"PAGE_SIZE",1):
            with patch.object(repair,"plan_group",stop_after_group):
                plan=await repair.preview(ctx,None,{}, {},None)
            self.assertEqual((plan["status"],plan["group_count"]),("scan_paused",1))
            ctx.filmrepair_stop=False
            plan=await repair.preview(ctx,None,{}, {},None,await repair.state(db))
            self.assertEqual((plan["status"],plan["checked"],plan["group_count"]),("preview",4,2))

if __name__=="__main__":
    unittest.main()


class ReviewedEnrichedRepair(unittest.IsolatedAsyncioTestCase):
    async def test_alias_and_mixed_identity_repair(self):
        import asyncio,sys
        from unittest.mock import patch,AsyncMock
        import film_repair as repair
        from catalogue_visibility import load_rules
        cfg={"custom_promos":["pfm"]}
        observations=[
            ("ForrestGump",1994,"ForrestGump.(1994) REMASTERED 720p V2 BRRip x265 HEVCBay.mkv",""),
            ("One Flew Over the Cuckoo s Nest",1975,"@moviezday.One_Flew_Over_the_Cuckoo_s_Nest_1975.mkv",""),
            ("X-MenThe Last Stand",2006,"[PFM] X-MenThe.Last.Stand.2006.480p.BluRay.mkv",""),
            ("X-MenDays of Future Past",2014,"[PFM] X-MenDays.of.Future.Past.2014.480p.BluRay.mkv",""),
            ("OM Operation Mole",2026,"OM.Operation.Mole.2026.1080p.10Bit.NF.WEB-DL.Tamil.DDP5.mkv","OM.Operation.Mole.2026.1080p.10Bit.NF.WEB-DL.Tamil.DDP5.1.DS4K-themoviesboss"),
        ]
        rules=load_rules(); sources=[]; targets=[]; docs=[]
        for i,(title,year,raw,cap) in enumerate(observations):
            source=film(title,year);rule=rules[source["_id"]];dest=film(rule["target_title"],rule["target_year"],10)
            d=file("alias"+str(i),source,raw,cap=cap)
            sources.append(source);targets.append(dest);docs.append(d)
            docs.extend(file("canon"+str(i)+"-"+str(j),dest,rule["target_title"]+f" ({year}).720p.mkv") for j in range(10))
            self.assertEqual(parse_filename(raw,promos=["pfm"]).title,rule["target_title"])
            self.assertEqual(repair.proposed_reviewed_catalogue_move(source,d,rule,cfg)[0]["target"],dest["_id"])
            self.assertIsNone(repair.proposed_reviewed_catalogue_move(source,{**d,"cap":"Different Film (2013)"},rule,cfg)[0])
        mixed=film("Mj",2013,2);sources.append(mixed)
        for i,title in enumerate(("Krrish 3","Percy Jackson Sea Of Monsters")):
            dest=film(title,2013,10);targets.append(dest)
            d=file("mixed"+str(i),mixed,f"@Mj_Hevc {title} (2013) 720p BRRip.mkv");docs.append(d)
            docs.extend(file("mixedcanon"+str(i)+"-"+str(j),dest,title+" (2013).720p.mkv") for j in range(10))
            self.assertEqual(repair.proposed_reviewed_catalogue_move(mixed,d,None,cfg)[0]["target"],dest["_id"])
            self.assertIsNone(repair.proposed_reviewed_catalogue_move({**mixed,"n":3},d,None,cfg)[0])
            self.assertIsNone(repair.proposed_reviewed_catalogue_move(mixed,{**d,"n":"@Mj_Hevc Another Film (2013).mkv"},None,cfg)[0])
        db=SimpleNamespace(films=ScanColl(sources+targets),files=ScanColl(docs),skips=ScanColl(),settings=ScanColl())
        ctx=SimpleNamespace(store=SimpleNamespace(db=db),index=FilmIndex(),catalogue_lock=asyncio.Lock(),
                            variant_cache=SimpleNamespace(invalidate=lambda _:None),filmrepair_stop=False)
        with patch.dict(sys.modules,{"handlers":SimpleNamespace(_edit=AsyncMock())}):
            plan=await repair.preview(ctx,None,cfg,{},None,scope=repair.REVIEWED_SCOPE)
            self.assertEqual((plan["proposed"],plan["checked"],plan["group_count"]),(7,6,6))
            groups=[await repair.get_group(db,plan,i) for i in range(plan["group_count"])]
            group=next(g for g in groups if g["source"]["_id"]==mixed["_id"])
            self.assertIsNone(group["redirect"])
            self.assertTrue(group["all_files"])
            self.assertEqual(len({a["target"] for a in group["actions"]}),2)
            plan["status"]="applying"
            await repair.run_apply(ctx,None,plan,cfg,None)
            self.assertEqual((plan["applied"],plan["held"]),(7,0))
            self.assertIsNone(ctx.index.get(mixed["_id"]))
            self.assertEqual(ctx.index.resolve(mixed["_id"]),mixed["_id"])
