import unittest
from release_filename import preferred_filename
from ui import group_settings_screen

class ReleaseFilenameTests(unittest.TestCase):
    def test_trinity_extension(self):
        short="Trinity.2026.S01E07.Bigger.Than.Countries.720p.NF.WEB-DL.mkv"
        full="Trinity.2026.S01E07.Bigger.Than.Countries.720p.NF.WEB-DL.x265.10Bit-Pahe.in.mkv"
        self.assertEqual(preferred_filename(short,full+"\n\n➠ Join : @EXIVUM"),full)
        self.assertEqual(preferred_filename(short,full[:-4]),full)
    def test_different_release_not_adopted(self):
        short="Trinity.2026.S01E07.720p.x264.mkv"
        for cap in ("Trinity.2026.S01E07.720p.x265-Pahe.mkv","Trinity.2026.S01E08.720p.x264-Pahe.mkv","Trinity.2026.S01E07.720p.x264-Pahe.mp4","Trinity.2026.S01E07.720p.x264 @group"):
            self.assertEqual(preferred_filename(short,cap),short)
    def test_independent_group_controls(self):
        text,rows=group_settings_screen({"group_metadata_enabled":False,"group_images_enabled":True})
        self.assertIn("Group Metadata: <b>OFF</b>",text)
        self.assertIn("Group Images: <b>ON</b>",text)
        self.assertTrue({"gst:meta","gst:img"} <= {b.data for row in rows for b in row})
