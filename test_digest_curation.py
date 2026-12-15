import unittest
from film_digest_control import restore_order
from film_digest_control import rank as rank_sids

class DigestCurationTests(unittest.TestCase):
    def test_manual_order_survives_refresh(self):
        self.assertEqual(restore_order(["a","b","c"],["b","a","gone"],3),["b","a","c"])
        self.assertEqual(restore_order(["a","b"],["b","b","a"],1),["b"])
    def test_default_popularity(self):
        self.assertEqual(rank_sids({"a":{"popularity":2},"b":{"popularity":9}},["a","b"]),["b","a"])
