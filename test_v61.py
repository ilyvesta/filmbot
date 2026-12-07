import unittest
from film_repair import targeted_rows, targeted_action
class Targeted(unittest.TestCase):
    def test_frozen_registry(self):
        rows=targeted_rows("targeted")
        self.assertEqual(len(rows),524)
        self.assertEqual(len(targeted_rows("timestamps")),135)
        self.assertEqual(len(targeted_rows("aliases")),358)
        self.assertEqual(len(targeted_rows("promos")),31)
        for r in rows:
            s={"_id":r["source"],"t":r["source_title"],"y":r["source_year"]}
            d={"_id":r["uid"],"f":r["source"],"n":r["name"],"x":r["ext"],"cap":r["caption"],"c":r["channel"],"m":r["message"],"z":r["size"]}
            self.assertEqual(targeted_action(s,d,r)["target"],r["target"])
            self.assertIsNone(targeted_action(s,dict(d,n="changed.mkv"),r))
            self.assertIsNone(targeted_action(dict(s,locked=True),d,r))
            self.assertIsNone(targeted_action(s,dict(d,c=0),r))
