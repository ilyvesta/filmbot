import unittest
from bot_menu import command_specs
from store import DEFAULTS
from ui import home_screen, credits_screen, donate_method_screen, stars_screen
class PublicUXTests(unittest.TestCase):
    def test_menu(self):
        names=[name for name,_ in command_specs(True)]
        self.assertEqual(names[:4],["start","play_stats","rank","play"])
        self.assertEqual(names[-1],"credits")
        self.assertNotIn("stats",names) # reserved for administrators
        self.assertNotIn("play",[name for name,_ in command_specs(False)])
    def test_credits_and_home(self):
        text,rows=home_screen(DEFAULTS,"Sam",25)
        self.assertNotIn("identities",text)
        self.assertEqual(rows[-1][0].data,"nav:credits")
        credits,_=credits_screen()
        self.assertIn("https://cinechroma.app/",credits)
        self.assertIn("https://www.themoviedb.org/",credits)
        self.assertIn("not endorsed or certified by TMDB",credits)
    def test_donation_details(self):
        text,rows=donate_method_screen({"title":"Payment","type":"crypto","details":"Network: BEP20"},0,uid=123456789)
        self.assertNotIn("123456789",text)
        self.assertIn("BEP20",text)
        self.assertIn("permanent loss",text)
        self.assertEqual(rows[0][0].data,"dn:claimidx:0")
        self.assertNotIn("123456789",stars_screen(123456789)[0])
