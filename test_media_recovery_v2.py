import unittest
from types import SimpleNamespace as N
from media_audit import observe
from media_reference import selectable,configure_channel_range

class MediaAuditTests(unittest.TestCase):
    def test_exact_identity_and_missing_are_distinct_from_unknown(self):
        row={"_id":"uid","c":-1001,"m":12}
        self.assertIsNone(observe(row,None,"c","m"))
        self.assertIsNone(observe(row,N(id=13,empty=True),"c","m"))
        self.assertEqual(observe(row,N(id=12,empty=True),"c","m"),{"source_state":"missing"})
        m=N(id=12,chat=N(id=-1001),document=N(file_unique_id="uid",file_id="cached"))
        self.assertEqual(observe(row,m,"c","m"),{"source_state":"verified","tg_file_id":"cached"})
        m.has_protected_content=True
        self.assertEqual(observe(row,m,"c","m"),{"source_state":"verified"})
        m.document.file_unique_id="other"
        self.assertEqual(observe(row,m,"c","m"),{"source_state":"mismatch"})
        m.chat.id=-1002
        self.assertIsNone(observe(row,m,"c","m"))
    def test_no_reference_is_not_the_same_as_missing(self):
        self.assertTrue(selectable(N()))
        self.assertFalse(selectable(N(source_state="missing",tg_file_id=None)))
        self.assertTrue(selectable(N(source_state="missing",tg_file_id="cached")))
    def test_modern_configured_channel_range(self):
        from pyrogram import utils
        old=getattr(utils,"MIN_CHANNEL_ID",None)
        try:
            configure_channel_range([-1005637590725])
            self.assertEqual(utils.get_peer_type(-1005637590725),"channel")
        finally:
            if old is not None:utils.MIN_CHANNEL_ID=old

from unittest.mock import AsyncMock
from store import FileRec,MemoryStore
class FilmRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_rebind_exact_identity_preserves_association_and_counts(self):
        st=MemoryStore()
        old=FileRec("uid","canonical",-1001,12,size=123,name="Original")
        await st.add_files([old],{"canonical":("Original",2020)})
        self.assertEqual(await st.rebind_recovered([("uid",-1002,20,"cached")],set()),{})
        self.assertEqual(old.ch,-1001)
        self.assertEqual(await st.rebind_recovered([("uid",-1002,20,"cached")],{-1002}),{"uid":"canonical"})
        self.assertEqual((old.ch,old.mid,old.film,old.name,old.tg_file_id),(-1002,20,"canonical","Original","cached"))
        self.assertEqual(await st.rebind_recovered([("uid",-1002,19,"older")],{-1002}),{"uid":"canonical"})
        self.assertEqual(old.mid,20)
        self.assertEqual((await st.get_film("canonical"))["n"],1)
        self.assertEqual(await st.rebind_recovered([("other",-1002,30,"other")],{-1002}),{})
        self.assertEqual(len(st.files),1)
        new=FileRec("distinct","canonical",-1002,30,size=123,tg_file_id="different")
        added,known,look=await st.add_files([new],{"canonical":("Original",2020)},recovery_channels={-1002})
        self.assertEqual([r.uid for r in added],["distinct"])
        self.assertEqual((await st.get_film("canonical"))["n"],2)
    async def test_live_queue_keeps_only_eligible_reference(self):
        import asyncio
        from handlers import on_channel_file
        ctx=N(cfg=N(file_channels={-1002}),auto_queue=asyncio.Queue(),catchup_high={})
        m=N(chat=N(id=-1002),id=20,caption="",document=N(file_name="Example.2020.mkv",file_size=123,file_unique_id="uid",file_id="cached"),video=None,audio=None)
        await on_channel_file(ctx,None,m)
        self.assertEqual((await ctx.auto_queue.get()).document.file_id,"cached")
        m.has_protected_content=True
        await on_channel_file(ctx,None,m)
        self.assertIsNone((await ctx.auto_queue.get()).document.file_id)
