"""Narrow dated aliases and compound uploader headers; no live services."""
import unittest
from parse import parse_filename
from normalize import normalize
from catalogue_visibility import load_rules
from index import FilmIndex


class FranchiseAudit(unittest.TestCase):
    def test_compound_headers(self):
        samples = (
            ("@MJ_HEVC_The_Matrix_1999_English_720p_10bit_Bluray_6CH_x265_Hevc.mkv","The Matrix",1999),
            ("@FC_HEVC..Back.To.The.Future.III.1990.720p.BR.x265.HEVC.mkv","Back to the Future Part III",1990),
            ("@CK_HEVC_A_Prayer_Before_Dawn_2017.MKV","A Prayer Before Dawn",2017),
            ("@MM_HEVC_Ae_Dil_Hai_Mushkil_2016.mkv","Ae Dil Hai Mushkil",2016),
            ("@Clipmate_Movie_The_Matrix_Reloaded_2003_720p_Hevc_BluRay_Hollywood.mkv","The Matrix Reloaded",2003),
            ("Mzone_Back_to_the_Future_1985_720p_10bit_BluRay_6CH_x265_PSA.mkv","Back to the Future",1985),
            ("Mzone] Show Me Love.1998 720p WEBRip x264 AAC YTS.mkv","Show Me Love",1998),
            ("ECT - Back To The Future 2 (1989) HD.mkv","Back to the Future Part II",1989),
            ("🎥Cinematic World🖤The Prestige.2006.480p.HDRip.mp4","The Prestige",2006),
            ("@filmeh کانال فیلمه Taxi.Driver.1976.mkv","Taxi Driver",1976),
            ("@ytsmovies_The.Brothers.Grimsby.2016.720p.BluRay.x264.mp4","The Brothers Grimsby",2016),
            ("@hindi_movie_The_Darjeeling_Limited_2007_Dual_Audio_Hindi_300MB.mkv","The Darjeeling Limited",2007),
        )
        for name,title,year in samples:
            with self.subTest(name=name):
                p=parse_filename(name)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_exact_dated_franchise_shapes(self):
        for name,title,year in (
            ("The_Matrix_2_Reloaded_2003720p_BDRip.mkv","The Matrix Reloaded",2003),
            ("The Matrix 3 (2003) @movies4download 720p Hindi.mkv","The Matrix Revolutions",2003),
            ("the.matrix.4.resurrections.2021.720p.web.hevc.x265-rmteam.mkv","The Matrix Resurrections",2021),
            ("01. The MATRIX - Movie (1999 - 720p BluRay).mp4","The Matrix",1999),
            ("02. The Matrix - RELOADED (2003 - 720p BluRay).srt","The Matrix Reloaded",2003),
            ("03. The Matrix - REVOLUTIONS (2003 - 720p BluRay).mp4","The Matrix Revolutions",2003),
            ("Back.to.the.Future.III.1990.720p.mkv","Back to the Future Part III",1990),
            ("Gladiator.2.2024.720p.WEB-DL.ENGLiSH.x264-BAUCKLEY.mkv","Gladiator II",2024),
            ("@C_V The Silence of the Lambs (1991 English.mkv","The Silence of the Lambs",1991),
            ("The.Silence.Of.The.Lambs.1991© Telegram movies.mkv","The Silence of the Lambs",1991),
            ("@MM_New_The_Matrix_Revolutions_2003English.mkv","The Matrix Revolutions",2003),
            ("GC_The_Lord_of_the_Rings_The_Fellowship_of_the_Ring_2001_EXTENDED.mkv","The Lord of the Rings: The Fellowship of the Ring",2001),
            ("11.The.Lord.of.the.Rings.the.Fellowship.of.the.Ring2001.720p,[Intermedia™].mp4","The Lord of the Rings: The Fellowship of the Ring",2001),
        ):
            with self.subTest(name=name):
                p=parse_filename(name)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_no_general_sequel_or_prefix_strip(self):
        for name,title,year in (
            ("The.Matrix.2.2004.720p.mkv","The Matrix 2",2004),
            ("The.Matrix.2.720p.mkv","The Matrix 2",None),
            ("Back.to.the.Future.Part.2.1990.720p.mkv","Back to the Future Part 2",1990),
            ("Gladiator.1992.mkv","Gladiator",1992),
            ("Movie.Madness.1982.720p.mkv","Movie Madness",1982),
            ("Mzone North Wind 2020.mkv","Mzone North Wind",2020),
            ("ECT North Wind 2020.mkv","ECT North Wind",2020),
            ("02. The Matrix - RELOADED (1999 - 720p BluRay).mp4","02 The Matrix RELOADED",None),
            ("Taxi.Driver.1954.720p.mkv","Taxi Driver",1954),
            ("A.Taxi.Driver.2017.720p.mkv","A Taxi Driver",2017),
        ):
            with self.subTest(name=name):
                p=parse_filename(name)
                self.assertEqual((normalize(p.title),p.year),(normalize(title),year))

    def test_reviewed_search_retains_distinct_sequels(self):
        ix=FilmIndex(); rules=load_rules()
        r=[v for v in rules.values() if v["target_title"] in ("The Matrix","The Matrix Reloaded","The Matrix Revolutions")]
        for v in r:
            ix.add_films([(v["target_title"],v["target_year"],100,0,(),v["target"]),
                          (v["title"],v["year"],1,0,(),v["source"])])
        ix.set_visibility_rules(rules)
        self.assertEqual(ix.search("The Matrix 2 Reloaded").hits[0].film.title,"The Matrix Reloaded")
        self.assertEqual(ix.search("The Matrix 3 Revolutions").hits[0].film.title,"The Matrix Revolutions")
        self.assertEqual(ix.search("The Matrix").hits[0].film.title,"The Matrix")
