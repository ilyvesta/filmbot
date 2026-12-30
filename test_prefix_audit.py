import unittest
from film_repair import proposed_prefix_move, target_valid, ensure_target, PREFIX_TITLE_QUERY
from index import film_id
from normalize import normalize
import re

def source(title,year=2018):
    return {"_id":film_id(normalize(title),year),"t":title,"y":year,"n":1}
def file(name,**kw):
    return {"_id":"file","n":name,"x":"MKV","c":-1,"m":1,"z":100,**kw}

class PrefixEvidenceTests(unittest.TestCase):
    def test_prefix_matches_only_removed_header(self):
        for stored,raw,clean,year in [
            ("B The Princess Switch","@I_M_D_B The.Princess.Switch.2018.480p.WEB-DL.mkv","The Princess Switch",2018),
            ("Linkz The Avengers","@MJ_Linkz_The_Avengers_2012_BDRip_Tamil.mkv","The Avengers",2012),
            ("Tamil Demonte Colony","@FBM_Tamil.Demonte.Colony.2015.HDrip.mkv","Demonte Colony",2015),
            ("Channel The Fall","Channel @I_M_D_B The.Fall.2006.720p.BluRay.mkv","The Fall",2006),
        ]:
            a,reason=proposed_prefix_move(source(stored,year),file(raw),{})
            self.assertIsNone(reason)
            self.assertEqual(a["target"],film_id(normalize(clean),year))
            self.assertTrue(a["require_video_evidence"])
            self.assertIsNotNone(re.search(PREFIX_TITLE_QUERY,stored,re.I))
    def test_unproven_or_conflicting_evidence_held(self):
        s=source("B The Princess Switch")
        for row,old in [
            (file("The.Princess.Switch.2018.720p.mkv"),s),
            (file("@Unknown_B_The.Princess.Switch.2018.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2019.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv",cap="A caption"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),source("Wrong Title The Princess Switch")),
            (file("@I_M_D_B The.Princess.Switch.2018.S01E01.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),dict(s,locked=True))
        ]:
            self.assertIsNone(proposed_prefix_move(old,row,{})[0])

class Cursor:
    def __init__(self,rows): self.rows=rows
    def limit(self,n): return Cursor(self.rows[:n])
    async def __aiter__(self):
        for row in self.rows: yield row
class Films:
    def __init__(self,d): self.d=d; self.writes=0
    async def find_one(self,q): return self.d
    async def update_one(self,*a,**k): self.writes+=1
class Files:
    def __init__(self,rows): self.rows=rows
    def find(self,*a,**kw): return Cursor(self.rows)

class TargetEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_destination_needs_own_matching_video_and_cannot_be_created(self):
        from types import SimpleNamespace
        s=source("B The Princess Switch")
        a,_=proposed_prefix_move(s,file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),{})
        f=Films(source("The Princess Switch"))
        db=SimpleNamespace(films=f,files=Files([{"n":"Other Film.2018.720p.mkv"}]))
        self.assertFalse(await target_valid(db,a,require_existing=True))
        with self.assertRaises(RuntimeError): await ensure_target(db,a,1)
        self.assertEqual(f.writes,0)
        db.files=Files([{"n":"The.Princess.Switch.2018.720p.mkv"}])
        self.assertTrue(await target_valid(db,a,require_existing=True))
        await ensure_target(db,a,1)
        self.assertEqual(f.writes,0)


class ObservedReleaseHandleTests(unittest.TestCase):
    def test_exact_observed_at_handles_and_group_candidates(self):
        from parse import parse_filename
        cases = [
            ("MoviezzClub Jack Reacher Never Go Back", "@MoviezzClub_Jack.Reacher.Never.Go.Back.2016.720p.mkv", "Jack Reacher Never Go Back", 2016),
            ("ML Anugraheethan Antony", "@ML_Anugraheethan_Antony_2021_720p.mkv", "Anugraheethan Antony", 2021),
            ("TM LMO Aiyaary", "@TM_LMO Aiyaary 2018 Hindi 480p HEVC.mkv", "Aiyaary", 2018),
            ("Cinematic world Notebook", "@Cinematic_world Notebook.2006.720p.mkv", "Notebook", 2006),
            ("Mc Media Bachelor Party", "@Mc_Media Bachelor Party [2012] HDRip.mkv", "Bachelor Party", 2012),
            ("Horror Box Cabin Fever", "@Horror_Box Cabin Fever (2016) HDRip.mkv", "Cabin Fever", 2016),
            ("Rarefilms The Wind Will Carry Us", "@Rarefilms_The.Wind.Will.Carry.Us.1999.DVDRip.avi", "The Wind Will Carry Us", 1999),
            ("PM Linkz Annabelle", "@PM_Linkz Annabelle [2014] 480p.mkv", "Annabelle", 2014),
            ("TamilDubbed Toy Story 2", "@CC_TamilDubbed.Toy.Story.2.1999.BluRay.mkv", "Toy Story 2", 1999),
            ("Dvdd World Seventh Son", "@DVDD_WORLD SEVENTH SON 2014 720p.mkv", "Seventh Son", 2014),
            ("Moviez Time 211", "@Moviez_Time 211[2018][English]WEB-DL.mkv", "211", 2018),
            ("SF Links The Guardians", "@SF_Links.The.Guardians.2017.720p.mkv", "The Guardians", 2017),
            ("cinemaathattakam chanel Rigodon", "@cinemaathattakam_chanel Rigodon (2012).avi", "Rigodon", 2012),
            ("a2z moviez Danny", "@a2z_moviez Danny (2020).mkv", "Danny", 2020),
            ("Movies Trigger Interstellar", "@Movies_Trigger_Interstellar_2014_BDRip.mkv", "Interstellar", 2014),
            ("Mallu Rockers Decoys", "@Mallu_Rockers Decoys[2004][DVDRip].mkv", "Decoys", 2004),
            ("bb movie Outside the Wire", "@bb_movie.Outside.the.Wire.2021.720p.mkv", "Outside the Wire", 2021),
            ("Sinhala Movies Pitasakwala", "@Sinhala_Movies Pitasakwala_2008.mkv", "Pitasakwala", 2008),
            ("CinemaBucket Nenjam Marappathillai", "@CinemaBucket_Nenjam_Marappathillai_2021_720p.mkv", "Nenjam Marappathillai", 2021),
            ("PM Mallu Love Action Drama", "@PM_Mallu.Love.Action.Drama.2019.HDrip.mkv", "Love Action Drama", 2019),
            ("ACF movies Anjani Putra", "@ACF_movies Anjani Putra _2017_ Kannada HDTVRip.mkv", "Anjani Putra", 2017),
        ]
        for stored, raw, title, year in cases:
            with self.subTest(stored=stored):
                parsed = parse_filename(raw)
                self.assertEqual((normalize(parsed.title), parsed.year), (normalize(title), year))
                self.assertEqual(parsed.kind, "movie")
                self.assertIsNotNone(re.search(PREFIX_TITLE_QUERY, stored, re.I))
                move, reason = proposed_prefix_move(source(stored, year), file(raw, x=parsed.ext), {})
                self.assertIsNone(reason)
                self.assertEqual(move["target"], film_id(normalize(title),year))
                self.assertTrue(move["require_existing"] and move["require_video_evidence"])

    def test_no_bare_label_or_missing_evidence_is_stripped_by_new_rule(self):
        from parse import strip_audited_prefix
        for value in ("Horror Box.2019.mkv", "Cinematic World.2020.mkv",
                      "Tamil Padam.2010.mkv", "@TM_LMO Unconfirmed Title",
                      "@RarefilmsExtra_The.Film.2019.mkv", "@ML_Unknown"):
            with self.subTest(value=value):
                self.assertEqual(strip_audited_prefix(value), value)


class MetadataPlaceholderTests(unittest.TestCase):
    def test_mixed_subtitles_each_require_independent_dated_video_target(self):
        from film_repair import proposed_placeholder_move
        old=source('2001 Malayalam Subtitles',None)
        for title in ('Samsara','Amelie','Lagaan'):
            raw=f'@WMR_{title}.2001.Malayalam.Subtitles.srt'
            a,why=proposed_placeholder_move(old,dict(file(raw,cap='[HM].'+raw),x='SRT'),{})
            self.assertIsNone(why)
            self.assertEqual(a['target'],film_id(normalize(title),2001))
            self.assertTrue(a['require_existing'] and a['require_video_evidence'])
        for raw,extra in (('@WMR_Amelie.2000.Malayalam.Subtitles.srt',{}),('@WMR_Amelie.2001.Korean.Subtitles.srt',{}),('@WMR_Amelie.2001.Malayalam.Subtitles.srt',{'cap':'Other Film (2001)'}),('Amelie.2001.Malayalam.Subtitles.srt',{}),('@WMR_Amelie.2001.Malayalam.Subtitles.S01E01.srt',{})):
            self.assertIsNone(proposed_placeholder_move(old,dict(file(raw,**extra),x='SRT'),{})[0],raw)
    def test_numeric_titles_preserved(self):
        from film_repair import proposed_placeholder_move,proposed_placeholder_or_year_move
        self.assertIsNone(proposed_placeholder_move(source('2012',None),file('2012.2009.720p.mkv'),{})[0])
        self.assertEqual(proposed_placeholder_or_year_move(source('2012',None),file('2012.2009.720p.mkv'),{})[0]['target'],film_id(normalize('2012'),2009))
        self.assertIsNone(proposed_placeholder_move(source('2001 A Space Odyssey',None),file('@WMR_2001.A.Space.Odyssey.1968.1080p.mkv'),{})[0])
    def test_glued_release_year_with_known_prefix(self):
        from parse import parse_filename
        p=parse_filename('DVDWO_8_Thottakkal_2017Tamil_1080p_HQ_HDRip_X265_HEVC_AAC_1GB.mkv')
        self.assertEqual((normalize(p.title),p.year),('8 thottakkal',2017))
        self.assertEqual(normalize(parse_filename('DVDWO_Unknown_Title.mkv').title),'dvdwo unknown title')

    def test_generic_subtitle_label_does_not_create_movie(self):
        from parse import parse_filename,parse_best,is_junk
        self.assertTrue(is_junk(parse_filename('Subtitle : English.srt').title))
        self.assertEqual(normalize(parse_best('Subtitle : English.srt','Amelie (2001)').title),'amelie')
        self.assertEqual(parse_filename('The Subtitle (2010).mkv').year,2010)
        self.assertFalse(is_junk(parse_filename('Subtitle : English.mp4').title))

class LeadingPromoRepairTests(unittest.TestCase):
    def test_verified_compound_prefixes_and_cvm_dot(self):
        from parse import parse_filename,strip_audited_prefix
        cases=[
            ("CVM King Arthur Legend of the Sword","CVM.King.Arthur.Legend.of.the.Sword.2017.480p.BluRay.mkv","King Arthur Legend of the Sword",2017),
            ("Movies Roberrt","@EE_MOVIES_Roberrt_2021_Kannada_WEB_HDRip_x264_MP3.mkv","Roberrt",2021),
            ("Movies Minnaram","@Star_Movies_Minnaram_1994_Malayalam.mp4","Minnaram",1994),
            ("Movies Dont Breathe 2","@YT_Movies_Dont_Breathe_2_2021_480p_WEB_HD_x264.mkv","Dont Breathe 2",2021),
            ("Movies Uriyadi 2","@MALAYALAM_MOVIES_URIYADI_2_2019.mkv","Uriyadi 2",2019),
            ("movies cafe Snake Eyes G I Joe Origins","@Hezz_movies_cafe_Snake_Eyes_G_I_Joe_Origins_2021_720p_AMZN_WEB.mkv","Snake Eyes G I Joe Origins",2021),
            ("movies katta official Malang","movies_katta_official.Malang(2020).Hindi.480p.mkv","Malang",2020),
        ]
        for old,raw,title,year in cases:
            with self.subTest(raw=raw):
                self.assertNotEqual(strip_audited_prefix(raw),raw)
                p=parse_filename(raw);self.assertEqual((normalize(p.title),p.year),(normalize(title),year))
                a,why=proposed_prefix_move(source(old,year),file(raw,cap="[HM]."+raw),{})
                self.assertIsNone(why)
                self.assertEqual(a["target"],film_id(normalize(title),year))
                self.assertTrue(a["require_existing"] and a["require_video_evidence"])

    def test_copied_caption_is_not_conflict_or_independent_title(self):
        from film_repair import verbatim_filename_caption
        raw="@BM_Links.Death.Race.2.2010.720p.BRrip.x264.mp4"
        s=source("BM Links Death Race 2",2010)
        for cap in (raw,"[HM]."+raw):
            self.assertTrue(verbatim_filename_caption(raw,cap))
            a,why=proposed_prefix_move(s,file(raw,cap=cap,x="MP4"),{})
            self.assertIsNone(why)
            self.assertEqual(a["target"],film_id(normalize("Death Race 2"),2010))
        for cap in ("[HM]."+raw+"\nAnother Film (2010)","[HM]."+raw.replace("2010","2011"),"Death Race 2 (2010)","[OTHER]."+raw):
            self.assertFalse(verbatim_filename_caption(raw,cap))
            self.assertIsNone(proposed_prefix_move(s,file(raw,cap=cap,x="MP4"),{})[0])

    def test_yearless_source_requires_real_dated_filename_and_destination(self):
        from film_repair import needs_strict_prefix
        s=source("Movies Dhairyam",None)
        raw="@Mallu_Movies_Dhairyam__2017__Kannada.mkv"
        d=file(raw)
        self.assertTrue(needs_strict_prefix(s,d,{}))
        a,why=proposed_prefix_move(s,d,{})
        self.assertIsNone(why)
        self.assertEqual((a["title"],a["year"]),("Dhairyam",2017))
        self.assertTrue(a["require_existing"] and a["require_video_evidence"])
        self.assertIsNone(proposed_prefix_move(s,file("@Mallu_Movies_Dhairyam.mkv"),{})[0])
        self.assertIsNone(proposed_prefix_move(source("Movies Dhairyam",2021),d,{})[0])
        self.assertIsNone(proposed_prefix_move(dict(s,locked=True),d,{})[0])

    def test_no_generic_movies_or_cvm_word_rule(self):
        from parse import strip_audited_prefix
        for raw in ("Movies Like This.2019.720p.mkv","CVM Story 2019.720p.mkv",
                    "CVM.Story.2019.mkv","@Unknown_Movies_Story_2019_720p.mkv",
                    "@EE_MOVIES_Unknown_Title.mkv","@EE_MOVIES_EXTRA_Unknown_Title.mkv"):
            self.assertEqual(strip_audited_prefix(raw),raw)

    def test_targeted_scope_has_only_three_families(self):
        from film_repair import LEADING_PROMOS_QUERY,LEADING_PROMOS_SCOPE,PREFIX_SCOPES
        self.assertIn(LEADING_PROMOS_SCOPE,PREFIX_SCOPES)
        for text in ("BM LINKS Contagion","CVM King Arthur","Movies Anarkali","movies"):
            self.assertIsNotNone(re.search(LEADING_PROMOS_QUERY,text,re.I))
        for text in ("The Movies","Movie Fanatics Notebook","Cinematic World Notebook","CVMore Story"):
            self.assertIsNone(re.search(LEADING_PROMOS_QUERY,text,re.I))

class December28PromoTests(unittest.TestCase):
    def test_new_exact_source_forms(self):
        from parse import parse_filename
        from film_repair import PROMO_FOLLOWUP_QUERY,MHJ_PROMO_QUERY
        cases=[
            ("F&T Super Deluxe","F&T_Super_Deluxe_2021_Telugu_Org_Vers_1080p_HEVC.mkv","Super Deluxe",2021),
            ("CT™️ War And Peace","CT™️_War_And_Peace_1956_1080p_BRRip.mkv","War And Peace",1956),
            ("Cinema Company Ezra","Cinema_Company Ezra (2017) Malayalam DVDRip x264.mkv","Ezra",2017),
            ("DVDWO Praja","DVDWO Praja (2001) Malayalam HDRip X264.mkv","Praja",2001),
            ("DVDWORLD Mumbai Police","DVDWORLD Mumbai Police 2013 malayalam 720p.mp4","Mumbai Police",2013),
            ("RWD My Sassy Girl","RWD.My.Sassy.Girl.2001.1080p.BluRay.mkv","My Sassy Girl",2001),
            ("HCF Evil Dead 2","HCF_Evil Dead 2(1987)English_720p.mkv","Evil Dead 2",1987),
            ("Cw Thatrom Thookrom","@CW_THATROM_THOOKROM_2020_Tamil_WEB_DL_720p.mkv","Thatrom Thookrom",2020),
            ("CB NETFLIX Geralds Game","@CB_NETFLIX.Geralds.Game.2017.720p.WEBRip.mkv","Geralds Game",2017),
            ("mal mm Chess","@mal_mm.Chess.2006.HDRip.h264.mp4","Chess",2006),
            ("MS 4U Judwaa","@MS_4U Judwaa (1997) 720p DVdrip.mkv","Judwaa",1997),
            ("AM It Chapter Two","@AM_ It Chapter Two (2019) BDRip x264.mkv","It Chapter Two",2019),
            ("AM Eternals","AM_Eternals.2021.480p.WEB-DL.mkv","Eternals",2021),
            ("M HJ So I Married the Anti-fan","M.HJ.So.I.Married.the.Anti-fan.2016.480p.mp4","So I Married the Anti-fan",2016),
        ]
        for old,raw,title,year in cases:
            with self.subTest(raw=raw):
                parsed=parse_filename(raw)
                self.assertEqual((normalize(parsed.title),parsed.year,parsed.kind),(normalize(title),year,"movie"))
                self.assertTrue(re.search(PREFIX_TITLE_QUERY,old,re.I))
                self.assertTrue(re.search(PROMO_FOLLOWUP_QUERY,old,re.I) or re.search(MHJ_PROMO_QUERY,old,re.I))
                row=file(raw,x=parsed.ext,cap="[HM]."+raw)
                a,why=proposed_prefix_move(source(old,year),row,{})
                self.assertIsNone(why)
                self.assertEqual(a["target"],film_id(normalize(title),year))
                self.assertTrue(a["require_existing"] and a["require_video_evidence"])
                self.assertIsNone(proposed_prefix_move(source(old,year+1),row,{})[0])
                self.assertIsNone(proposed_prefix_move(source(old,year),{**row,"cap":"Different title (2020)"},{})[0])

    def test_ambiguous_words_and_delimiters_are_preserved(self):
        from parse import strip_audited_prefix,parse_filename
        for raw in ("AM_I_OK_2022_720p.mkv","AM_Radio.2021.720p.mkv",
                    "AM_Eternals.2018.480p.mkv","AM_Unknown.2020.720p.mkv",
                    "F&T Actual Film 2020 720p.mkv","RWD Actual Film 2020 720p.mkv",
                    "HCF Actual Film 2020 720p.mkv","CW Actual Film 2020 720p.mkv",
                    "Cinema Company.2012.720p.mkv","@CB_NETFLIX_Unknown.mkv",
                    "DVDWORLD 2014 720p.mkv","CT™_Unknown.mkv"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_audited_prefix(raw),raw)
        self.assertEqual(normalize(parse_filename("AM_I_OK_2022_720p.mkv").title),"am i ok")

    def test_mhj_episode_markers_routed_to_series_without_film_move(self):
        from parse import parse_filename
        for raw,title,episode in [
            ("m.hj.Hide.and.Seek.E05-E06.mkv","Hide and Seek",5),
            ("M.HJ.My.Friend.is.an.Alien.E10-480p.WEB-DL.KS.mkv","My Friend is an Alien",10),
            ("M.hj.Nokdu Flower.E13-14.mkv","Nokdu Flower",13),
            ("M.HJ.MOTHER.E5.MKV","Mother",5),
        ]:
            with self.subTest(raw=raw):
                p=parse_filename(raw)
                self.assertEqual((normalize(p.title),p.kind,p.episode),(normalize(title),"series",episode))
                self.assertIsNone(proposed_prefix_move(source("M HJ "+title,None),file(raw),{})[0])
        # No guessing that a bare number is an episode.
        self.assertEqual(parse_filename("m.hj.Pink Lipstick 112 480p dubbed.mkv").kind,"movie")

    def test_second_sweep_verified_source_forms(self):
        from parse import parse_filename
        from film_repair import PROMO_FOLLOWUP_QUERY
        cases=[
            ('ALL Movies Gunjan Saxena The Kargil Girl', 'ALL_Movies_Gunjan_Saxena_The_Kargil_Girl_2020_NF_WEBDL_AAC_x264.mkv', 'Gunjan Saxena The Kargil Girl', 2020, 2020),
            ('AMH Justice League', 'AMH Justice League 2017 720p BluRay x264.MKV', 'Justice League', 2017, 2017),
            ('Ccineclub-Thaamirabharani', 'Ccineclub-Thaamirabharani_2008_Tamil_Movie.mp4', 'Thaamirabharani', 2008, 2008),
            ('Cinema villa THE BODY', 'Cinema_villa THE BODY (2019) Hindi HDRip.mkv', 'The Body', 2019, 2019),
            ('Cinema world Spyder', 'Cinema world_Spyder (2017) Malayalam @popcorntimeofficial.mkv', 'Spyder', 2017, 2017),
            ('Cinemaa Company Inferno', 'Cinemaa_Company Inferno 1980 BluRay 720p AsOri (AtlaN64.Com).mkv', 'Inferno', 1980, 1980),
            ('colorkannadi moviezz Size Zero', '@colorkannadi_moviezz Size Zero (2015) Tamil HDRip.mkv', 'Size Zero', 2015, 2015),
            ('DVDWOPW Kappela', 'DVDWOPW Kappela.2020.Mal.720p.WEB-DL.HEVC @mpeg7.mkv', 'Kappela', 2020, 2020),
            ('erotic mm Basic Instinct', '@erotic_mm.Basic.Instinct.1992.480p.BRRip.x264.Esub.mkv', 'Basic Instinct', 1992, 1992),
            ('Mammookka Media Kasaba', '@Mammookka_Media - Kasaba(2016)[MLM]DVDRip.mkv', 'Kasaba', 2016, 2016),
            ('MAPTAP Deva', 'MAPTAP Deva (1995)Full movie HDRip .mp4', 'Deva', 1995, 1995),
            ('MASHOBUC Three Billboards Outside Ebbing Missouri', 'MASHOBUC_Three_Billboards_Outside_Ebbing_Missouri_2017_480p.mkv', 'Three Billboards Outside Ebbing Missouri', 2017, 2017),
            ('Mc Moviez Van Helsing', '@Mc_Moviez Van Helsing [2004] BDRip [Tamil _ Telugu].mkv', 'Van Helsing', 2004, 2004),
            ('MOLLYWO Pulimurugan', '@MOLLYWO_Pulimurugan_2016_Malayalam_BLU_RAY_1080p_x265_HEVC_AAC.mkv', 'Pulimurugan', 2016, 2016),
            ('mollywood 1 Under World', '@mollywood_1 Under World 2019 Malayalam.mkv', 'Under World', 2019, 2019),
            ('Movie Blasters1 Sulthan', '@Movie_Blasters1 Sulthan(2021)Tamil.720p HDRip.AVC.DDP5.1.mkv', 'Sulthan', 2021, 2021),
            ('MoviesHub SARPATTA PARAMBARAI', 'MoviesHub_SARPATTA_PARAMBARAI_2021_Tamil_HQ_HDRip_250MB_x264_AAC.mkv', 'Sarpatta Parambarai', 2021, 2021),
            ('Pm All Ala Vaikunthapurramloo', 'Pm_All Ala Vaikunthapurramloo (2020) HD.MKV', 'Ala Vaikunthapurramloo', 2020, 2020),
            ('Rated X Obsessed', '@Rated_X Obsessed.2014.720p.BluRay.mkv', 'Obsessed', 2014, 2014),
            ('WorldCinemaToday Fast And Furious 6', 'WorldCinemaToday_Fast_And_Furious_6_2013_Tamil_Dubbed_Full_Movie.mkv', 'Fast And Furious 6', 2013, 2013),
            ('uTEAM Find Me Guilty', 'uTEAM_Find_Me_Guilty_2006_BRRip.mp4', 'Find Me Guilty', 2006, 2006),
        ]
        for old,raw,title,year,source_year in cases:
            with self.subTest(raw=raw):
                parsed=parse_filename(raw)
                self.assertEqual((normalize(parsed.title),parsed.year,parsed.kind),(normalize(title),year,"movie"))
                self.assertTrue(re.search(PROMO_FOLLOWUP_QUERY,old,re.I))
                a,why=proposed_prefix_move(source(old,source_year),file(raw,x=parsed.ext),{})
                self.assertIsNone(why)
                self.assertEqual(a["target"],film_id(normalize(title),year))
                self.assertTrue(a["require_existing"] and a["require_video_evidence"])

    def test_second_sweep_ordinary_titles_and_numeric_title(self):
        from parse import strip_audited_prefix,parse_filename
        for raw in ("All Movies Ever Made.2020.720p.mkv", "Cinema World.2020.720p.mkv",
                    "Cinema World Actual Film.2020.720p.mkv", "Rated X.2000.720p.mkv",
                    "PM All Actual Film.2020.720p.mkv", "AMHExtra Actual Film.2020.720p.mkv",
                    "WorldCinemaToday.2020.720p.mkv", "@Mammookka_MediaExtra.Film.2020.mkv",
                    "DVDWORLD 2014 720p.mkv"):
            self.assertEqual(strip_audited_prefix(raw),raw,raw)
        raw="DVDWORLD 1983 2014 Malayalam movie 480p 400 mb.mp4"
        self.assertEqual((normalize(parse_filename(raw).title),parse_filename(raw).year),("1983",2014))
        a,why=proposed_prefix_move(source("DVDWORLD 1983",2014),file(raw,x="MP4"),{})
        self.assertIsNone(why)
        self.assertEqual(a["target"],film_id("1983",2014))


class NumberedIntermediaTests(unittest.TestCase):
    def test_observed_rank_requires_exact_group_title_and_year(self):
        from parse import parse_filename
        raw="189.Annie.Hall.1977.720p,[Intermedia™].mp4"
        self.assertEqual(parse_filename(raw).title,"Annie Hall")
        move,reason=proposed_prefix_move(source("189 Annie Hall",1977),file(raw),{})
        self.assertIsNone(reason)
        self.assertEqual(move["target"],film_id(normalize("Annie Hall"),1977))
        self.assertTrue(move["require_existing"])
        for unknown in ("189.Annie.Hall.1977.720p.mp4","189.Annie.Hall.1980.720p,[Intermedia™].mp4","12.Angry.Men.1957.720p,[Intermedia™].mp4"):
            self.assertTrue(parse_filename(unknown).title[0].isdigit())
