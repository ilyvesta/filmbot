import unittest
from parse import parse_filename
from normalize import normalize


class JanuaryParserAudit(unittest.TestCase):
    def test_dated_technical_suffix_underscore_boundary(self):
        for name, title, year, resolution in (
            ("Avengers_Infinity_War_2018720p_BDRip.mkv", "Avengers Infinity War", 2018, "720p"),
            ("Spider_Man_Homecoming_2017720p_BDRip.mkv", "Spider Man Homecoming", 2017, "720p"),
            ("Doctor_Strange_2016BDRip_Original_Auds_Tamil_Telugu_x264.mkv", "Doctor Strange", 2016, None),
        ):
            with self.subTest(name=name):
                p = parse_filename(name)
                self.assertEqual((p.title, p.year, p.resolution), (title, year, resolution))
        p = parse_filename("Film.2018720people.mkv")
        self.assertEqual((p.title, p.year), ("Film 2018720people", None))

    def test_corroborated_release_labels(self):
        for name, title, year in (
            ("TIF_HW_Guardians_of_the_Galaxy_2014_BluRay_720p_HEVC_x265_DAud.mkv", "Guardians of the Galaxy", 2014),
            ("TIF_HW_Rise_of_The_Planet_of_The_Apes_2011_BluRay_480p_x264_DualAud.mkv", "Rise of The Planet of The Apes", 2011),
            ("OB.Tenet.2020.English.HDRip.720p.mkv", "Tenet", 2020),
            ("OB_Shang_Chi_and_the_Legend_of_the_Ten_Rings_2021_480p_BluRay.mkv", "Shang Chi and the Legend of the Ten Rings", 2021),
            ("@FBM_Dubbed.Doctor.Strange.2016.Tamil.Telugu.x264.ESubs.mkv", "Doctor Strange", 2016),
            ("@FBM_Dubbed.Aquaman.2018.IMAX.BDrip.Tam.Tel.mkv", "Aquaman", 2018),
            ("@SwM_Links_Guardians_of_the_Galaxy_2014_BDRip_Tamil_Telugu_x264.mkv", "Guardians of the Galaxy", 2014),
            ("SM4_Generation Wolf 2016.mkv", "Generation Wolf", 2016),
            ("SM4_Trust No 1(2019).mkv", "Trust No 1", 2019),
        ):
            with self.subTest(name=name):
                p = parse_filename(name)
                self.assertEqual((p.title.casefold(), p.year), (title.casefold(), year))

    def test_ambiguous_labels_are_preserved(self):
        for name, title in (
            ("OB North Wind 2020 720p.mkv", "OB North Wind"),
            ("OB.The.Movie.2020.mkv", "OB The Movie"),
            ("SM4 North Wind 2020 720p.mkv", "SM4 North Wind"),
            ("TIF HW North Wind 2020 720p.mkv", "TIF HW North Wind"),
        ):
            with self.subTest(name=name):
                self.assertEqual(parse_filename(name).title.casefold(), title.casefold())


if __name__ == "__main__":
    unittest.main()

class EnrichedUploaderPrefixTests(unittest.TestCase):
    def test_two_observed_tagged_prefixes(self):
        for raw,title,year in [
            ("@mfmixgujarati_A_Christmas_carol_2009_BRRip_gujarati_english.mkv","A Christmas Carol",2009),
            ("@mxg00_Cloudy_with_a_Chance_of_Meatballs_2_2013_.mkv","Cloudy with a Chance of Meatballs 2",2013),
        ]:
            p=parse_filename(raw)
            self.assertEqual((normalize(p.title),p.year),(normalize(title),year))
        self.assertEqual(normalize(parse_filename("MFMixGujarati.2020.720p.mkv").title),"mfmixgujarati")

class FollowupUploaderTests(unittest.TestCase):
    def test_dated_exact_uploader_forms(self):
        for raw,title,year in (
            ("HN_Cheraathukal_2021_Malayalam_HDRip_250MB_x264_MP3_ESub.mkv","Cheraathukal",2021),
            ("HN_Anu_and_Arjun_2021_HDRip_400MB.mkv","Anu and Arjun",2021),
            ("@Mc_Paradiso Those Who Wish Me Dead (2021).mkv","Those Who Wish Me Dead",2021),
            ("@Mc_Paradiso_Army_of_the_Dead_2021_HQ_HDRip_x264_English_Hindi_450MB.mkv","Army of the Dead",2021),
        ):
            p=parse_filename(raw)
            self.assertEqual((normalize(p.title),p.year),(normalize(title),year))
        self.assertEqual(normalize(parse_filename("HN_Grahanam_700MB.mkv").title),"hn grahanam")
        self.assertEqual(normalize(parse_filename("HN.2021.720p.mkv").title),"hn")
        self.assertEqual(normalize(parse_filename("HN_2021.mkv").title),"hn")

class DragonBallEpisodeTests(unittest.TestCase):
    def test_observed_episode_forms_not_movies(self):
        for raw in ("αηιмє ¢нαηηєℓ 001. Dragon Ball Super.mp4",
                    "Αηιмє ¢нαηηєℓ 106 Dragon Ball Super.mp4 Eng.mkv",
                    "[HorribleSubs] Dragon Ball Super - 69 [480p].mkv",
                    "Dragon Ball Super Episod 41.mp4",
                    "Dragon Ball HEROES - 10 [720p] Eng Subbed.mp4",
                    "Dragon_Ball_z_episode_1_and_2_in_Tamil_Uploaded_by_@Tamilcar.mkv"):
            self.assertEqual(parse_filename(raw).kind,"series",raw)
        for raw in ("Dragon Ball Super: Broly (2018).mkv","Dragon Ball Z Movie 13 Wrath of the Dragon.mkv",
                    "Dragon Ball Z Super Android 13 1992.mkv","Dragon Ball Super Super Hero 2022.mkv",
                    "αηιмє ¢нαηηєℓ 001 Dragon Ball Super Broly.mp4"):
            self.assertEqual(parse_filename(raw).kind,"movie",raw)
