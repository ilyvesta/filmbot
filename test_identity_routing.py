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

    async def test_verified_hurt_locker_regional_year_routes_only_to_live_target(self):
        source=ident("The Hurt Locker",2009)
        target=ident("The Hurt Locker",2008)
        rows={target:{"title":"The Hurt Locker","year":2008,"n":33}}
        self.assertEqual(await resolve_parsed_identity(self.ctx({},rows),"| The Hurt Locker",2009),(target,"The Hurt Locker",2008))
        self.assertEqual(await resolve_parsed_identity(self.ctx({}),"The Hurt Locker",2009),(source,"The Hurt Locker",2009))
        self.assertEqual(await resolve_parsed_identity(self.ctx({},rows,locks={source:("The Hurt Locker",2009)}),"The Hurt Locker",2009),(source,"The Hurt Locker",2009))
        ctx=self.ctx({},rows)
        self.assertEqual(await resolve_parsed_identity(ctx,"Other Film",2009),(ident("Other Film",2009),"Other Film",2009))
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

class WiderParsingAuditTests(unittest.TestCase):
    def test_live_prefix_regressions(self):
        examples=[
            ("@I_M_D_B The.Princess.Switch.2018.480p.WEB-DL.PerDub.mkv","The Princess Switch",2018),
            ("Channel @I_M_D_B The.Fall.2006.720p.BluRay.Persian.Dubbed.mkv","The Fall",2006),
            ("@MJ_Linkz_The_Avengers_2012_BDRip_Tamil_+_Telugu_x264_450MB.mkv","The Avengers",2012),
            ("@MC_4U Manam.2014.TamilDubbed.HDRip.mkv","Manam",2014),
            ("|@CC_Links.The.New.Janitor.1914.360p.Short.Film.mp4","The New Janitor",1914),
            ("@FBM_x265.The.Equalizer.2.2018.720p.BluRay.HEVC.mkv","The Equalizer 2",2018),
            ("@Mallu_Movies_The Matrix _1999_720p 5.1 BRRiP x264.mkv","The Matrix",1999),
            ("@Irfan_Ali_786_Filmy4Cab_com_Saani_Kaayidham_2022_New_South_Unofficial.mkv","Saani Kaayidham",2022),
            ("@Team_HDT - Baasha (1995) Tamil 360p HDTV - 770MB.mkv","Baasha",1995),
            ("@CC_New.The.Death.Of.Superman.2018.720p.BluRay.x264.YIFY.mp4","The Death Of Superman",2018),
            ("Telegram @chuksmediaofficial for more\nMortal_Kombat_2021_.mp4","Mortal Kombat",2021),
            ("[HK] Join @ғanѕzz\n.\n.\n.The Legend Of Drunken Master (1994).mp4","The Legend Of Drunken Master",1994),
            ("Tg @MoviesHuntHD The Hobbit 2012 Dual.mkv","The Hobbit",2012),
            ("The Hunger Games Mockingjay Part 2 2015720p.mkv","The Hunger Games Mockingjay Part 2",2015),
            ("Spider Man Into the Spider Verse 2018BDRip.mkv","Spider Man Into the Spider Verse",2018),
            ("The Lord of the Rings The Two Towers 2002Extended.mkv","The Lord of the Rings The Two Towers",2002),
        ]
        for raw,title,year in examples:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_followup_observed_uploader_prefixes(self):
        for raw,title,year in [
            ("@Cine_Beacon.Joseph.2018.Malayalam.DVDRip.885MB.mkv","Joseph",2018),
            ("Film_Corner_Tg Sura [2010] Tamil HDRip 300Mb 360p.mp4.mp4","Sura",2010),
            ("@Film_Corner_Tg Kirik Party (2016) - DVDRip - 700MB.mkv","Kirik Party",2016),
            ("@MOHLK_MG | Mission Impossible Fallout 2018 720p BRRip HEVC.mp4","Mission Impossible Fallout",2018),
        ]:
            p=parse_filename(raw);self.assertEqual((normalize(p.title),p.year),(normalize(title),year))
        for raw,title in [
            ("Cine Beacon 2018 720p.mkv","Cine Beacon"),
            ("Film Corner 2019 720p.mkv","Film Corner"),
            ("Movie Theater Massacre 2023 720p.mp4","Movie Theater Massacre"),
            ("Tamil Padam 2010 720p.mkv","Tamil Padam"),
            ("Radhe Shyam Telugu 2022 720p.mkv","Radhe Shyam Telugu"),
        ]:
            self.assertEqual(normalize(parse_filename(raw).title),normalize(title))

    def test_guard_against_false_identity_or_series(self):
        from parse import is_junk
        p=parse_filename("@I_M_D_B Are.You.Human.Too.E27-E28.540p.HDTV.PerSub.mkv")
        self.assertEqual((p.kind,p.title,p.episode),("series","Are You Human Too",27))
        self.assertTrue(is_junk(parse_filename("Video 2026-10-18 16-59-05.mp4").title))
        for raw,title in [("Channel Island 2020 720p.mkv","Channel Island"),("New World 2013 720p.mkv","New World"),("Mallu Movies 2010 HDRip.mkv","Mallu Movies"),("I Am 2010 720p.mkv","I Am"),("2012 2009 720p.mkv","2012")]:
            self.assertEqual(normalize(parse_filename(raw).title),normalize(title))


class LiveRecoveryHandleTests(unittest.TestCase):
    def test_exact_tagged_handles_with_release_evidence(self):
        # Synthetic filename variants based on corroborated dated identities.
        for handle, title, year in [
            ("mw_linkz","Singam 3",2017),
            ("mv_pd","The Killing",1956),
            ("cb_linkz","Tughlaq Durbar",2021),
            ("hezz_movies","The Matrix Reloaded",2003),
            ("cb_links","American Pie Presents Beta House",2007),
            ("pm_old","Malootty",1990),
            ("movie_collectionx","The Darling Wife",2021),
            ("cinema_villa","Pokkiri",2007),
            ("c4_villa","Parava",2017),
            ("mmmoviemaniac_","Mommy",2014),
            ("cinema_petty","Don Jon",2013),
            ("mc_bollywood","Haseen Dillruba",2021),
            ("mc_linkzz","Ramaleela",2017),
            ("telugupalaka_ht","The Dark Knight",2008),
            ("yt_movies","The Hating Game",2021),
            ("gd_cs","Lotawana",2022),
            ("f_khj","You Are My Pet",2011),
            ("movie_fanatics","Irul",2021),
            ("tamilmv_live","Unpaused",2020),
            ("cinemagramz_new","Ira",2018),
            ("country_fellows","Arjun Reddy",2017),
            ("el_chats","Corpse Bride",2005),
            ("fp_mg","Night Teeth",2021),
            ("mm_all","Jumanji",1995),
            ("mt_new","Kannum Kannum Kollaiyadithaal",2020),
            ("pf_hw","The Wolf of Wall Street",2013),
            ("pm_tamil","Niram",1999),
            ("swm_links","Maara",2021),
            ("uhd_moviess","Aquaman",2018),
        ]:
            for separator in (" ", ".", " | "):
                with self.subTest(handle=handle, separator=separator):
                    p=parse_filename(f"@{handle}{separator}{title} {year} 720p BluRay.mkv")
                    self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_mohlk_delimited_underscore_variant(self):
        p=parse_filename("@MOHLK_MG_|_Cry_Macho_2021_720p.mkv")
        self.assertEqual((normalize(p.title),p.year),("cry macho",2021))

    def test_no_bare_unknown_or_undelimited_handle_stripping(self):
        from parse import strip_audited_prefix
        for raw in ("MW Linkz 2020 720p.mkv", "Movie Fanatics 2020 720p.mkv",
                    "@mw_linkz Title.mkv", "@mw_linkz_unknown Title 2020 720p.mkv",
                    "@unknown_handle Title 2020 720p.mkv", "@MOHLK_MG_The_Title_2020_720p.mkv"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_audited_prefix(raw),raw)

class HurtLockerPrefixTests(unittest.TestCase):
    def test_corroborated_bare_delimiters(self):
        for raw,title,year in [
            ("Infotainment_The Hurt Locker (2008) English.MKV","The Hurt Locker",2008),
            ("Infotainment_Pete's Dragon 2016.MKV","Pete's Dragon",2016),
            ("GC_The_Hurt_Locker_2008_720p_BluRay.mkv","The Hurt Locker",2008),
            ("GC.Blackstock.Boneyard.2021.720p.WEBRip.mkv","Blackstock Boneyard",2021),
            ("Film_pok.The.Hurt.Locker.2008.720p.BluRay.mp4","The Hurt Locker",2008),
            ("[HM].Film_pok.The.Hurt.Locker.2008.720p.BluRay.mp4","The Hurt Locker",2008),
            ("| The Hurt Locker (2009) 480p [Hindi+English] BluRay.mkv","The Hurt Locker",2009),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((p.title.casefold(),p.year),(title.casefold(),year))
    def test_bare_words_remain_untouched(self):
        from parse import strip_audited_prefix
        for raw in ("GC Story 2008 720p.mkv","GC_Story_2008.mkv","Infotainment Story 2008 720p.mkv","Infotainment_Story.mkv","Film pok Story 2008 720p.mkv","| Story.mkv"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_audited_prefix(raw),raw)

class StratifiedAuditRegressions(unittest.TestCase):
    def test_verified_filename_forms(self):
        for raw,title,year in [
            ("www_1TamilMV_art_Kandukondain_Kandukondain_2000_Tamil_HDRip_720p.mkv","Kandukondain Kandukondain",2000),
            ("www_1TamilMV_pw_Black_Widow_2021_HDRip_720p_Tamil_FanDub_Eng_950MB.mkv","Black Widow",2021),
            ("www.1TamilMV.art_Chasing_2021_Tamil_HDRip_400MB_x264_MP3_0.mkv","Chasing",2021),
            ("www_1TamilMV_one_Aadhavan_2009_Tamil_BluRay_720p_x264_DD5_1_192Kbps.mkv","Aadhavan",2009),
            ("www_1TamilMV_vin_THIMMARUSU_2021_Telugu_HDRip_400MB_x264_MP3_ESub.mkv","THIMMARUSU",2021),
            ("www_1TamilMV_email_Anbulla_Ghilli_2022_Tamil_HQ_HDTV_Rip_250MB_x264_AAC.mkv","Anbulla Ghilli",2022),
            ("www_1TamilMV_nl_Uppena_2021_Telugu_HDRip_720p_HEVC_DD+5_1_192Kbps.mkv","Uppena",2021),
            ("www_1TamilMV_org_WALTER_2020_Tamil_HDRip_400MB_x264_MP3_0.mkv","WALTER",2020),
            ("www.1TamilMV.live UNHINGED 2020 BR Rip Tamil Telugu 200MB ES.mkv","UNHINGED",2020),
            ("www_1TamilMV_pro_Blood_Money_2021_HQ_HDRip_x264_Tamil_+_Telugu_250MB.mkv","Blood Money",2021),
            ("www_1TamilMV_Space_Sarkaru_Vaari_Paata_2022_Tamil_HQ_HDRip_720p_x264.mkv","Sarkaru Vaari Paata",2022),
            ("www_TamilMv_city_Aagadu_2014_720p_Bluray_x264_5_1_1_5GB.mkv","Aagadu",2014),
            ("www_TamilMV_bid_OH!_BABY_2019_Telugu.mkv","OH! BABY",2019),
            ("www_TamilMV_mx_Kavan_2017_Tamil.mp4","Kavan",2017),
            ("www_MovieZcorNer_ga_MARAKKAR_ARABIKKADALINTE_SIMHAM_2021_Malayalam.mkv","MARAKKAR ARABIKKADALINTE SIMHAM",2021),
            ("www_TamilRockers_by_Harry_Potter_and_the_Order_of_the_Phoenix_2007.mkv","Harry Potter and the Order of the Phoenix",2007),
            ("NewRelease.PAGGLAIT.2021.Hindi.HD.400MB.mkv","PAGGLAIT",2021),
            ("MM.The Exorcism of Emily Rose.2005.BDRip.Multi.mkv","The Exorcism of Emily Rose",2005),
            ("MM_Pistha_2022_Tamil_HQ_HDRip_720p_HEVC_x265_DD_5_1_192Kbps_&_AAC.mkv","Pistha",2022),
            ("CG_The_Kung_Fu_Master_2020_720p_10bit_AMZN_WEBDL_HEVC_AAC.mkv","The Kung Fu Master",2020),
            ("DSG.Season.1989.720p.WEBRip.H265.10bit.2CH.mkv","Season",1989),
            ("KDG_Train to Busan 2: Peninsula_2020_Kmovie.mp4","Train to Busan 2: Peninsula",2020),
            ("@CVM_The_Chronicles_of_Narnia_The_Voyage_of_the_Dawn_Treader_2010.mkv","The Chronicles of Narnia The Voyage of the Dawn Treader",2010),
            ("@Jesseverse_No_Time_To_Die_2021_Hin_Eng_Esub_720p_10bit_HEVC_BluRay.mkv","No Time To Die",2021),
            ("Movie_Fanatics_JATHI_RATNALU_2021_Telugu_HDRip_720p_x264_ESub.mkv","JATHI RATNALU",2021),
            ("VAKER_MEDIA_Kuberan_2002_Proper_Malayalam_360p_HDRip_RVG_400MB_.MKV","Kuberan",2002),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_targeted_followup_promos(self):
        for raw,title,year in [
            ("@a2z_moviez\n ANDHAGHAARAM(2020).mkv","ANDHAGHAARAM",2020),
            ("@troll_movies uthaman 2001 malayalam dvdrip.mp4","Uthaman",2001),
            ("Troll_movies_happy_husbands_2010.mkv","Happy Husbands",2010),
            ("cinema_kottaka Sherlock_Toms (2017).mkv","Sherlock Toms",2017),
            ("@Cinema_kottaka Stockholm.2019.English.Wbdl.X264.mkv","Stockholm",2019),
            ("@Moviez_India.Titanic (1997) DualAudio.mkv","Titanic",1997),
            ("Moviez_India.Forensic.2020.Telugu.mkv","Forensic",2020),
            ("@kdash_movies Yajamana 2019 Kannada .mkv","Yajamana",2019),
            ("@And_Flix.WALL-E (2008) ENGLISH 720p BluRay x265.HEVC 10bit.mkv","WALL-E",2008),
            ("@Cinimaa_In Mass 2015 Tamil Blu-ray 480p 400MB.mkv","Mass",2015),
            ("@TR_Malayalam Neram [2013] 360p BluRay Mal x264 JR.mkv","Neram",2013),
            ("@Emp_official How to train your Dragon (2010) Dual Audio 480.mkv","How to train your Dragon",2010),
            ("Emp_official_How_to_train_your_Dragon_2_2014_Dual_Audio_480p.mkv","How to train your Dragon 2",2014),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_labels_are_never_generic_words(self):
        from parse import strip_audited_prefix
        for raw in ("MM Story 2019 720p.mkv","MM_2019_720p.mkv","CG_Story_2019.mkv","DSG Story 2019 720p.mkv","New Release 2019 720p.mkv","www_Unknown_Site_Movie_2019_720p.mkv","www_1TamilMV_mystery_Movie_2019_720p.mkv","KDG_Story_2019_720p.mkv","Movie Fanatics 2019 720p.mkv","Troll Movies 2020 720p.mkv","TR Malayalam 2020 720p.mkv","Emp official 2020 720p.mkv","@Unverified_Example_2019_720p.mkv"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_audited_prefix(raw),raw)

    def test_verified_series_source_single_digit_markers(self):
        for raw,t,e in [("@filmserial_korean - Radio Romance E4 480p.mkv","Radio Romance",4),("@filmserial_korean - Radio Romance E9.srt","Radio Romance",9),("@F_KHJ.Welcome.E11-E12.mkv","Welcome",11)]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((p.kind,normalize(p.title),p.episode),("series",normalize(t),e))
        self.assertEqual(parse_filename("E4 2020 720p.mkv").kind,"movie")

class DeepScatterAuditRegressions(unittest.TestCase):
    def test_corroborated_domain_and_uploader_examples(self):
        for raw,title,year in [
            ("www_TamilBlasters_bid_Maanaadu_2021_Tamil_720p_HQ_HD_AVC_x264_AAC.mkv","Maanaadu",2021),
            ("www_7MovieRulz_cc_Eakam_2021_720p_Telugu_HQ_HDRip_HEVC_DD+_5_1_192Kbps.mkv","Eakam",2021),
            ("www_TamilBlasters_uk_Cinemakaran_2021_Tamil_HD_AVC_x264_AAC_400MB.mkv","Cinemakaran",2021),
            ("www_MovCr_st_The_Captain_2019_720p_BDRip_x264_DD5_1_Hin_ENG_1_1GB.mkv","The Captain",2019),
            ("www_DVDWap_Com_Swarna_Kaduva_2016.mkv","Swarna Kaduva",2016),
            ("www_Tamilblasters_wf_The_Hunger_Games_2012_BDRip_x264_Org_Audios.mkv","The Hunger Games",2012),
            ("www.TamilMV.io_Dhruva_2016_Telugu_HDRip_200MB_x264_MP3.mkv","Dhruva",2016),
            ("www_TamilBlasters_eu_Back_Packers_2021_Malayalam_HQ_HDRip_AAC_400MB.mkv","Back Packers",2021),
            ("www_1TamilMV_mx_KALA_2021_Telugu_Org_Vers_HDRip_720p_HEVC_AAC_700MB.mkv","Kala",2021),
            ("www_1TamilMV_guru_Parinayam_2021_Telugu_Org_Vers_HDRip_700MB_x264.mkv","Parinayam",2021),
            ("www_1TamilMV_golf_Akhanda_2021_Telugu_HQ_HDRip_400MB_x264_AAC_ESub.mkv","Akhanda",2021),
            ("www_TamilBlasters_re_Occupation_Rainfall_2020_1080p_HDRip_x264_Tamil.mkv","Occupation Rainfall",2020),
            ("www.TamilRockers.lv_Maanagaram_2017_[HDRip_x264_400MB_Tamil].mkv","Maanagaram",2017),
            ("www_TamilBlasters_pl_Uppena_2021_Telugu_720p_WEB_HDRip_x265_HEVC.mkv","Uppena",2021),
            ("www.x265lk.com.Veer.Zaara.2004.Hindi.720p.BRrip.x265.HEVC.mkv","Veer Zaara",2004),
            ("www_malayalamdubbed_ml_Pranayathil_Uzhappunnathu_Engane_2012_mlylm.mp4","Pranayathil Uzhappunnathu Engane",2012),
            ("www_TamilBlasters_ws_The_Hangover_2009_720p_BDRip_Tamil_+_Hindi.mkv","The Hangover",2009),
            ("www_1TamilMV_team_Odela_Railway_Station_2021_Telugu_HQ_HDRip_400MB.mkv","Odela Railway Station",2021),
            ("www_TamilRockers_to_Dhoom_3_2013_Tamil_Hin_Tel_Eng_720p_BDRip_1.mkv","Dhoom 3",2013),
            ("www_TamilBlasters_bz_Pudhukottaiyilirundhu_Saravanan_2003_Tamil.avi","Pudhukottaiyilirundhu Saravanan",2003),
            ("www_TamilRockers_ws_Chellamae_2004_Tamil_HDRip_x264_700MB_ESubs.mkv","Chellamae",2004),
            ("www_TamilBlasters_me_Ahaan_2019_Hindi_HDRip_x264_MP3_600MB_MSubs.mkv","Ahaan",2019),
            ("www_TamilRockers_com_Paruthiveeran_2007_Tamil_HDRip_MP3_x264_1_4GB.mkv","Paruthiveeran",2007),
            ("www_DVDWO_site_Vellithira_2003_Malayalam.mkv","Vellithira",2003),
            ("www_1TamilMV_us_Aniyankunjum_Thannalayathu_2019_Malayalam_HDRip.mkv","Aniyankunjum Thannalayathu",2019),
            ("www_DVDWO_pw_Venicile_Vyapari_2011.mp4","Venicile Vyapari",2011),
            ("www_1TamilMv_fun_Osthe_2011_Tamil_HDRip_x264_400MB_MP3.mkv","Osthe",2011),
            ("www_1TamilMV_bar_Tall_Girl_2019_HQ_HDRip_x264_Tam_+_Tel_+_Hin_450MB.mkv","Tall Girl",2019),
            ("www_TamilBlasters_one_7aum_Arivu_2011_Tamil_Final_Version_1080p.mkv","7aum Arivu",2011),
            ("www_1TamilMV_sbs_Malignant_2021_Tamil_HDRip_700MB_x264_HQ_Line_Aud.mkv","Malignant",2021),
            ("www_4MovieRulz_ag_COLD_CASE_2021_Malayalam_HDRip_x264_AAC_400MB.mkv","Cold Case",2021),
            ("www_7MovieRulz_sh_Love_You_Rachchu_2021_Kannada_HQ_HDRip_x264_MP3.mkv","Love You Rachchu",2021),
            ("www_1TamilMV_fans_Writer_2021_Telugu_TRUE_WEB_DL_1080p_HQ_HEVC_UNTOUCHED.mp4","Writer",2021),
            ("www.MovCr.to_Maryan_2013_Hindi_720p_HD_AVC_x264_1.1GB_Esubs.mkv","Maryan",2013),
            ("www_TamilBlasters_top_Spider_Man_No_Way_Home_2021_English_HQ_DVDScr.mkv","Spider Man No Way Home",2021),
            ("www_Tamilblasters_party_Madhuram_2021_1080p_HQ_HDRip_Tam_Tel_Hin.mkv","Madhuram",2021),
            ("www_HTPMovies_org_Atithi_Devo_Bhava_2022_480p_WEBRip_x265_Telugu.mkv","Atithi Devo Bhava",2022),
            ("www_TamilRockers_at_Thiri_2017_H.mkv","Thiri",2017),
            ("www_1TamilMV_cc_Kingsman_The_Golden_Circle_2017_BR_Rip_x264_Tamil.mkv","Kingsman The Golden Circle",2017),
            ("www_1TamilMV_cloud_Seththumaan_2022_HQ_HDRip_720p_HEVC_Tam_+_Tel.mkv","Seththumaan",2022),
            ("www_1TamilMV_work_Free_Guy_2021_BluRay_720p_HEVC_Tam_Tel_Hin_Eng.mkv","Free Guy",2021),
            ("www_2MovieRulz_gs_Hushaaru_2018_720p_Telugu_Proper_HDRip_x264_AAC.mkv","Hushaaru",2018),
            ("www_6MovieRulz_com_KAITHI_2020 HDRip_Org_Auds_Malayalam_+_Tamil.mkv","Kaithi",2020),
            ("www_Cpasbien_com_The_Sorcerer_And_The_White_Snake_2011_FRENCH_DVDRip.avi","The Sorcerer And The White Snake",2011),
            ("@OB_The_Lord_Of_The_Rings_The_Return_of_the_King_2003_720p_BR_x265.mkv","The Lord Of The Rings The Return of the King",2003),
            ("@GC_The_House_That_Would_Not_Die_1970_720p_BluRay_x264_AAC_YTS_MX.mp4","The House That Would Not Die",1970),
            ("@Le_Mas Intolerable Cruelty (2003) 720p BluRay x264 YTS.mp4","Intolerable Cruelty",2003),
            ("DVDWO_Aniyathipraavu_1997_MLYLM_SP_WEB_DL_720p_HEVC_AZR.mkv","Aniyathipraavu",1997),
            ("DVDWORLD_Perumazhakkalam_2004_malayalam.mkv","Perumazhakkalam",2004),
            ("FL_Shiddat 2021 Hindi .480p WEB-DL AAC DSNP x264 ESubs.mkv","Shiddat",2021),
            ("MF_Riders_of_Justice_2020_720p_10bit_AMZN_WEB_DL_x265_2CH_HEVC_MPEG7.mkv","Riders of Justice",2020),
            ("@TMW_CH Wolfwalkers (2020) 720p×264 ATVP WEB-DL.mp4","Wolfwalkers",2020),
            ("@Kande76_The.King.2019.720p.WEB-DL.mp4","The King",2019),
            ("CB_Vivaha_Bhojanambu_2021_HQ_HDRip_720p_HEVC_AAC_2_0_Tam_Tel_Kan.mkv","Vivaha Bhojanambu",2021),
            ("MC_BIRIYAANI (2021) 720p  MALAYALAM HEVC.mkv","Biriyaani",2021),
            ("MoviesClub_D_Railed_2018_UNCUT_480p_BluRay_Hollywood_Movie_Dual.mkv","D Railed",2018),
            ("MW_Urumi.2011.Malayalam.DVDRip.mp4","Urumi",2011),
            ("WML.Moana.2016.720p.BrRip.2CH.x265.HEVC-PSA.mkv","Moana",2016),
            ("NewRelease - TIME TO DANCE (2021) Hindi HDRip - 400MB - x264.mkv","Time to Dance",2021),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_no_generic_domains_or_bare_acronyms(self):
        from parse import strip_audited_prefix
        for raw in (
            "www_1TamilMV_unknownsuffix_Title_2020_720p.mkv",
            "www_unregistered_com_Title_2020_720p.mkv",
            "MC Story 2020 720p.mkv", "FL_2020_720p.mkv",
            "CB_Linkz_Unknown_2020_720p.mkv", "MW_Linkz_Unknown_2020_720p.mkv",
            "New Release - A Film 2020 720p.mkv", "DVD World 2020 720p.mkv",
            "MC_4U_Unknown_2020_720p.mkv", "WML Title 2020 720p.mkv",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(strip_audited_prefix(raw),raw)

if __name__ == "__main__":
    unittest.main()
