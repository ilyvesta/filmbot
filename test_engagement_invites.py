import unittest
from store import MemoryStore

class EngagementTests(unittest.IsolatedAsyncioTestCase):
    async def test_distinct_days_and_legacy(self):
        store=MemoryStore()
        store.users[7]={"ls":"2026-12-01"}
        await store.touch_user(7,"2026-12-02")
        await store.touch_user(7,"2026-12-02")
        self.assertFalse(await store.claim_invite(7,"survey","2026-12-02"))
        await store.touch_user(7,"2026-12-04")
        self.assertTrue(await store.claim_invite(7,"survey","2026-12-04"))
        self.assertFalse(await store.claim_invite(7,"survey","2026-12-04"))
        for i in range(5,17): await store.touch_user(7,f"2026-12-{i:02}")
        self.assertEqual(len((await store.get_user(7))["ad"]),14)
        self.assertTrue(await store.claim_invite(7,"game","2026-12-16"))
        self.assertFalse(await store.claim_invite(7,"game","2026-12-16"))
    async def test_survey_precedes_game(self):
        store=MemoryStore()
        for i in range(1,15):await store.touch_user(7,f"2026-12-{i:02}")
        self.assertTrue(await store.claim_invite(7,"survey","2026-12-14"))
        self.assertFalse(await store.claim_invite(7,"game","2026-12-14"))
        self.assertTrue(await store.claim_invite(7,"game","2026-12-15"))
    async def test_completed_survey_not_invited(self):
        store=MemoryStore()
        for i in range(1,4):await store.touch_user(7,f"2026-12-{i:02}")
        store.users[7]["sv"]=True
        self.assertFalse(await store.claim_invite(7,"survey","2026-12-03"))
