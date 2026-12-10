import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from group_search import allow_miss,identified,quality_query,normalize_quality,miss_mode
from request_replies import menu,prompt_key,deliver
class GroupSearchTests(unittest.TestCase):
    def test_modes_and_ownership(self):
        smart={"group_miss_mode":"smart"}
        self.assertTrue(allow_miss(smart,"Example 2024","movie"))
        self.assertTrue(allow_miss(smart,"Example S01E03","series"))
        self.assertFalse(allow_miss(smart,"Example S01E03","movie"))
        self.assertFalse(allow_miss(smart,"Example 2024","series"))
        self.assertFalse(allow_miss(smart,"thank you 2024","movie"))
        self.assertFalse(allow_miss(smart,"https://t.me/example","movie"))
        self.assertFalse(allow_miss({"group_miss_mode":"silent"},"Example 2024","movie"))
        self.assertTrue(allow_miss({"group_miss_mode":"all"},"Example","movie"))
        self.assertEqual(miss_mode({"group_silent_miss":True}),"smart")
    def test_quality_queries(self):
        self.assertEqual(quality_query("Example 2024 720p"),("Example 2024","720p"))
        self.assertEqual(quality_query("Example 4K"),("Example","2160p"))
        self.assertEqual(quality_query("Example 1080p 2024"),("Example 2024","1080p"))
        self.assertEqual(quality_query("Example 720p 1080p"),("Example 720p 1080p",None))
        self.assertEqual(normalize_quality("UHD"),"2160p")
class RequestReplyTests(unittest.IsolatedAsyncioTestCase):
    async def test_menu_and_delivery_accounting(self):
        key="a"*51
        req={"text":"Title & more","users":[1,2,2]}
        t,rows=menu(key,req)
        self.assertIn("Title &amp; more",t)
        self.assertTrue(all(len(b.data.encode())<=64 for row in rows for b in row))
        self.assertEqual(prompt_key(SimpleNamespace(text="Request admin reply\nKey: "+key)),key)
        send=AsyncMock(side_effect=[True,False])
        self.assertEqual(await deliver(send,None,req,"Check <title>"),(1,2))
        self.assertIn("Check &lt;title&gt;",send.await_args_list[0].args[2])
