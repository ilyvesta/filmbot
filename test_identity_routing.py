import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from identity_routing import final_target, resolve_parsed_identity
from index import film_id
from normalize import normalize
from parse import parse_filename

def ident(title, year):
    return film_id(normalize(title), year)

class IdentityRoutingTests(unittest.IsolatedAsyncioTestCase):
    def ctx(self, links, rows=None, locks=None, manual=None):
        rows = rows or {}
        return SimpleNamespace(title_routes=manual or {}, title_locks=locks or {},
            retired_index_links=links, store=SimpleNamespace(get_film=AsyncMock(side_effect=rows.get)))

    async def test_recreated_source_routes_to_canonical_title(self):
        source=ident("The Godfather Part 3",1990)
        target=ident("The Godfather Part III",1990)
        ctx=self.ctx({source:target},{source:{"title":"The Godfather Part 3","year":1990,"n":3},
            target:{"title":"The Godfather Part III","year":1990,"n":59}})
        self.assertEqual(await resolve_parsed_identity(ctx,"The Godfather Part 3",1990),
                         (target,"The Godfather Part III",1990))
        ctx.store.get_film.assert_awaited_once_with(target)

    async def test_chained_redirect(self):
        source=ident("Harry Potter 4",2005)
        target=ident("Harry Potter and the Goblet of Fire",2005)
        ctx=self.ctx({source:"aaaaaaaaaa","aaaaaaaaaa":target},
            {target:{"title":"Harry Potter and the Goblet of Fire","year":2005,"n":57}})
        self.assertEqual(await resolve_parsed_identity(ctx,"Harry Potter 4",2005),
                         (target,"Harry Potter and the Goblet of Fire",2005))

    async def test_missing_or_empty_destination_does_not_create_it(self):
        source=ident("Film Alias",2000)
        for rows in ({},{"aaaaaaaaaa":{"title":"Film","year":2000,"n":0}}):
            ctx=self.ctx({source:"aaaaaaaaaa"},rows)
            self.assertEqual(await resolve_parsed_identity(ctx,"Film Alias",2000),(source,"Film Alias",2000))

    async def test_manual_lock_wins(self):
        source=ident("Film Alias",2000)
        ctx=self.ctx({source:"aaaaaaaaaa"},locks={source:("Manual Film",2001)})
        self.assertEqual(await resolve_parsed_identity(ctx,"Film Alias",2000),(source,"Manual Film",2001))
        ctx.store.get_film.assert_not_awaited()

    async def test_new_identity_no_database_lookup(self):
        ctx=self.ctx({})
        self.assertEqual(await resolve_parsed_identity(ctx,"Ordinary Film",2000),
                         (ident("Ordinary Film",2000),"Ordinary Film",2000))
        ctx.store.get_film.assert_not_awaited()

    def test_cycles_null_and_bound(self):
        self.assertIsNone(final_target("a",{"a":"b","b":"a"},{},{}))
        self.assertIsNone(final_target("a",{"a":None},{},{}))
        self.assertIsNone(final_target("0",{str(i):str(i+1) for i in range(35)},{},{}))

class AuditedPromoTests(unittest.TestCase):
    def test_observed_filenames(self):
        for raw,title,year in [
            ("@MM_New Sivaji (2007) Tamil HDRIp x264 900MB.mkv","Sivaji",2007),
            ("@MM_New-Njan Prakashan [2018] Malayalam DVDRip- x264.mkv","Njan Prakashan",2018),
            ("@MM_Links Ulta (2019) Malayalam HQ WEB DL 570p HD.mkv","Ulta",2019),
            ("@MM_OLD  Runway (2004) Malayalam 720p WEBRip.mp4","Runway",2004),
            ("E4E Ratatouille _2007 BlueRay-Rip.mkv","Ratatouille",2007),
            ("E4E_Don_2_2011_Hindi_720p.mkv","Don 2",2011),
            ("αнмα∂ ғαιвεяs.Lion (2016) 720p BluRay.mkv","Lion",2016),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_new_recovery_uploader_variants(self):
        for raw,title,year in [
            ("@E4E_Rockers New Police Story 2004 Hindi Dual Audios BRRip.mkv","New Police Story",2004),
            ("@CC_All.Thiruvilayadal.Aarambam.2006.Tamil.HDRip.x264.400MB.mkv","Thiruvilayadal Aarambam",2006),
            ("@CC_All.Padikkathavan.2009.Tamil.HDRip.720p.x264.mkv","Padikkathavan",2009),
            ("@MM_Linkz Pretham 2 (2018) Malayalam HQ DVDRip V2.mkv","Pretham 2",2018),
            ("@Mm_Linkz Miss India (2020) Tamil WEB-DL 1080p x265.mkv","Miss India",2020),
            ("@Tamil_LinkzZ Udhayam NH4 (2013) Proper Tamil Itunes HDRip.mkv","Udhayam NH4",2013),
            ("@telugu_moviez_BELL_BOTTOM_2020_Telugu_Org_Vers_HDRip_720p_HEVC.mkv","Bell Bottom",2020),
            ("@TROLLDCOMPANY_Fifty_Shades_of_Grey_.mkv.mkv","Fifty Shades of Grey",None),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_bare_observed_uploader_labels(self):
        for raw,title,year in [
            ("Tamil_LinkZz Fight Club (1999) English 720p HEVC.mkv","Fight Club",1999),
            ("Tamil_LinkZz_Mathu_Vadalara_2019_Telugu_720p_X265_HEVC_Esubs.mkv","Mathu Vadalara",2019),
            ("MM_New_Geostorm__2017_720p_Proper.mkv","Geostorm",2017),
            ("MM_New - Happy Death Day _2017_ English HD.mkv","Happy Death Day",2017),
            ("MM_Linkz Eelam (2019) Malayalam HDRip.mkv","Eelam",2019),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_stacked_and_distinctive_recovery_labels(self):
        for raw,title,year in [
            ("@x265_E4E_Deadpool_2__2018_720p.mkv","Deadpool 2",2018),
            ("@x265_E4E_The_Equalizer_2014_720p.mkv","The Equalizer",2014),
            ("@x265_E4E_Ee_Ma_Yau__2018__Malayalam.mkv","Ee Ma Yau",2018),
            ("CK_Moviez Searching.2018.1080p.HC.HDRip.mp4","Searching",2018),
            ("CK_™_June_2019_Malayalam_720p.mkv","June",2019),
            ("CC_All.Barsaat.2005.Hindi.YTB.mp4","Barsaat",2005),
            ("CC_ALL_MOVIES2 lakshyam 2006 Tamil Movie.mkv","Lakshyam",2006),
            ("HEVC_Moviesz Gully Boy 2019 Hindi 1080p.mkv","Gully Boy",2019),
            ("mfmixdub_tube_2003.mp4","Tube",2003),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_unrelated_words_preserved(self):
        for raw,title in [
            ("New World 2013 720p.mkv","New World"),
            ("MM 2010 720p.mkv","MM"),
            ("CC Story 2010 720p.mkv","CC Story"),
            ("CK Story 2010 720p.mkv","CK Story"),
            ("WMR Story 2010 720p.mkv","WMR Story"),
            ("@x265_Unknown_Title_2010.mkv","x265 Unknown Title"),
            ("The E4E Story 2015 720p.mkv","The E4E Story"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(normalize(parse_filename(raw).title),normalize(title))


class RecoveryPrefixRegressionTests(unittest.TestCase):
    def test_actual_recent_catalogue_filenames(self):
        samples=[
            ("@FBM_Tamil.Demonte.Colony.2015.HDrip.AC3.5.1.mkv","Demonte Colony",2015),
            ("@BM_Links.The.Last.Samurai.2003.720p.BrRip.x264.YIFY.mp4","The Last Samurai",2003),
            ("@CC_X265.Gang.Leader.2019.Telugu.720p.HDRip.HEVC.mkv","Gang Leader",2019),
            ("@Tamilrockers_TG - Mundina Nildana (2019) Kannada HDRip.mkv","Mundina Nildana",2019),
            ("@Mc_South Kadavul Irukaan Kumaru [2016] Tamil HDRip.mkv","Kadavul Irukaan Kumaru",2016),
            ("@CINEMA_BEACON.Njan.Prakashan.2018.Mal.HD.400mb.mkv","Njan Prakashan",2018),
            ("@CINEMA_BEACON_Namukku_Parkkan_Munthirithoppukal_1986Malayalam_HDRip.mp4","Namukku Parkkan Munthirithoppukal",1986),
            ("@R_A_R_B_G_The_Fire_Within_1963_FRENCH_1080p_BluRay_H264_AAC_VXT.mkv","The Fire Within",1963),
            ("@Tamil_Moviesu Neevevaro (2018) Tamil HDRip.mkv","Neevevaro",2018),
            ("@Tamil_Fight_Club_1999_720p.mkv","Fight Club",1999),
            ("R_A_R_B_G_Aprile_1998_720p.mkv","Aprile",1998),
        ]
        for raw,title,year in samples:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_release_group_and_language_are_independent(self):
        p=parse_filename("Aprile.1998.720p.BluRay-R_A_R_B_G.mkv")
        self.assertEqual((p.title,p.year,p.group),("Aprile",1998,"RARBG"))
        p=parse_filename("@R_A_R_B_G_The_Fire_Within_1963_FRENCH_1080p_BluRay_H264_AAC_VXT.mkv")
        self.assertEqual(p.group,"VXT");self.assertIn("French",p.languages)
        self.assertNotIn("Tamil",parse_filename("@FBM_Tamil.Demonte.Colony.2015.HDrip.mkv").languages)
        self.assertIn("Malayalam",parse_filename("@CINEMA_BEACON_Namukku_Parkkan_Munthirithoppukal_1986Malayalam_HDRip.mp4").languages)

    def test_preserve_real_titles_and_unknown_handles(self):
        for raw,title in [("Tamil Padam 2010 720p.mkv","Tamil Padam"),("Hindi Medium 2017 720p.mkv","Hindi Medium"),
                          ("The Cinema Beacon 2020 720p.mkv","The Cinema Beacon"),("@Random_Handle_Example_2019_720p.mkv","Random Handle Example")]:
            self.assertEqual(normalize(parse_filename(raw).title),normalize(title))

if __name__ == "__main__":
    unittest.main()
