import unittest
from types import SimpleNamespace as N
from unittest.mock import AsyncMock
from media_reference import media_id,remember
from store import FileRec,_doc,_rec,MemoryStore

class MediaReferenceTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_id_and_protected_content(self):
        m=N(document=N(file_unique_id="unique",file_id="reusable"))
        self.assertEqual(media_id(m,"unique"),"reusable")
        self.assertIsNone(media_id(m,"other"))
        self.assertIsNone(media_id(N(document=m.document,has_protected_content=True),"unique"))
        self.assertIsNone(media_id(N(document=m.document,chat=N(has_protected_content=True)),"unique"))
        self.assertIsNone(media_id(N(empty=True),"unique"))
    async def test_legacy_records_and_reference_roundtrip(self):
        r=FileRec("unique","film",1,2)
        self.assertNotIn("tg_file_id",_doc(r))
        old=_rec({"_id":"unique",**_doc(r)})
        self.assertIsNone(old.tg_file_id)
        store=MemoryStore()
        await store.add_files([r],{"film":("Example",2026)})
        await remember(store,r,N(document=N(file_unique_id="unique",file_id="reusable")))
        self.assertEqual(_rec({"_id":"unique",**_doc(r)}).tg_file_id,"reusable")
        await store.add_files([FileRec("unique","film",1,2)],{"film":("Example",2026)})
        self.assertEqual((await store.get_file("unique")).tg_file_id,"reusable")
    async def test_reference_failure_does_not_remove_record(self):
        store=N(remember_media_id=AsyncMock(side_effect=RuntimeError("offline")),remove_file=AsyncMock())
        r=FileRec("unique","film",1,2)
        await remember(store,r,N(document=N(file_unique_id="unique",file_id="reusable")))
        store.remove_file.assert_not_awaited()
        self.assertIsNone(r.tg_file_id)
