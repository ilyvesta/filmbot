"""Regression cases from the December 2026 read-only catalogue audit."""
import unittest
from parse import parse_filename, is_junk
from normalize import normalize

class CatalogueParserTests(unittest.TestCase):
    def test_observed_filenames(self):
        cases = [
            ("@IM_Lockup_2020_Tamil _720p_HDRip_x265_HEVC_AAC_400MB_ESub.mkv", "Lockup", 2020),
            ("@IM_Pareeksha_2020_Hindi _720p_HDRip_x265_HEVC_MP3_450MB.mkv", "Pareeksha", 2020),
            ("@CU_ALL_Aakashaganga_2_2019_Malayalam_HQ_DVDRip 720p.mkv", "Aakashaganga 2", 2019),
            ("@CC_Day_of_the_Dead_Bloodline_2018 480p.mkv", "Day of the Dead Bloodline", 2018),
            ("@WMR_Thappad.1080p.WEBRip.x265.10bit.6CH.mkv", "Thappad", None),
            ("Movie.43.2013.1080p.BluRay.x265-RARBG.mp4", "Movie 43", 2013),
            ("(1932) Call Her Savage.mp4", "Call Her Savage", 1932),
            ("The Lion King 2019 @AVA English DVDRip - 480p.mkv", "The Lion King", 2019),
        ]
        for filename, title, year in cases:
            with self.subTest(filename=filename):
                parsed = parse_filename(filename)
                self.assertEqual(normalize(parsed.title), normalize(title))
                self.assertEqual(parsed.year, year)
                self.assertFalse(is_junk(parsed.title))
    def test_series_not_movie(self):
        self.assertEqual(parse_filename("@HEVC_Moviesz_The_Mandalorian_S01E06._1080p_HEVC.mkv").kind, "series")
    def test_technical_titles(self):
        for title in ("720p", "1080p", "480p English subtitle", "2160p", "Video 123"):
            self.assertTrue(is_junk(title), title)
        for title in ("Movie 43", "1917", "Se7en", "The Movie"):
            self.assertFalse(is_junk(title), title)

if __name__ == "__main__":
    unittest.main()
