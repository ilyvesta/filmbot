import unittest
from types import SimpleNamespace as N
from multipart_release import split_part, matching_parts
from parse import parse_best, parse_filename
from normalize import normalize
from store import FileRec, MemoryStore
import ui

class MultipartTests(unittest.IsolatedAsyncioTestCase):
    def rec(self, uid, suffix, base="Example.2025.1080p.WEB-DL", size=2097152000):
        return FileRec(uid, "f", -1, 1, size=size, name=base+suffix)

    def test_parsing(self):
        for suffix in (".mkv.001",".mkv.002",".mkv.zip.001",".part01.rar",".z01"):
            with self.subTest(suffix=suffix):
                p=parse_best("Example.2025.1080p.WEB-DL"+suffix)
                self.assertEqual((p.title,p.year,p.resolution,p.ext),("Example",2025,"1080p","SPLIT"))
        self.assertIsNone(split_part("Example.2025.1080p.mkv"))
        self.assertIsNone(split_part("Example.2025.001"))

    def test_pairing(self):
        one=self.rec("a",".mkv.001")
        two=self.rec("b",".mkv.002")
        other=self.rec("c",".mkv.002",base="Example.2025.1080p.WEBRip")
        archive=self.rec("d",".mkv.zip.002")
        self.assertEqual(matching_parts(one,[one,two,other,archive]), ([(2,two)],False))
        self.assertEqual(matching_parts(one,[one,two,self.rec("e",".mkv.002")]),([],True))
        self.assertEqual(split_part(one.name).label,split_part(two.name).label)
        self.assertNotEqual(split_part(one.name).label,split_part(other.name).label)

    async def test_size_dedupe_never_removes_distinct_parts(self):
        store=MemoryStore()
        records=[self.rec("a",".mkv.001"),self.rec("b",".mkv.002"),self.rec("c",".mkv.001"),self.rec("d",".mkv",base="Example.2025")]
        new,known,look=await store.add_files(records,{"f":("Example",2025)})
        self.assertEqual(len(new),4)
        self.assertEqual(look,[])
        self.assertEqual(await store.lookalikes(),[])
        self.assertIsNone(await store.existing_lookalike(records[0]))

    def test_caption(self):
        one=self.rec("a",".mkv.001")
        cap=ui.caption("Example",2025,one,10,source_caption="Wrong release",multipart_note="Some parts appear to be missing.")
        self.assertIn(one.name,cap)
        self.assertIn("Combine files",cap)
        self.assertNotIn(split_part(one.name).label,cap)
        self.assertIn("Some parts appear to be missing.",cap)
        _,rows=ui.film_screen("Example",2025,[one,self.rec("b",".mkv.002")],0,False)
        self.assertIn("Part 001",rows[0][0].text)
        self.assertIn("Part 002",rows[1][0].text)
        self.assertTrue(rows[0][0].text.endswith("Part 001"))
        self.assertNotIn(split_part(one.name).label,rows[0][0].text)

    def test_long_archive_buttons(self):
        one=self.rec("a",".part01.rar")
        records=[one]+[self.rec(f"part{n}",f".part{n:02d}.rar") for n in range(2,17)]
        companions,ambiguous=matching_parts(one,records)
        self.assertFalse(ambiguous)
        buttons=[b for row in ui.multipart_buttons("ExampleBot",one.film,companions) for b in row]
        self.assertEqual(len(buttons),15)
        self.assertEqual(buttons[-1].url,"https://t.me/ExampleBot?start=f_part16")
        longer=[(n,self.rec(f"p{n}",f".part{n:02d}.rar")) for n in range(2,32)]
        buttons=[b for row in ui.multipart_buttons("ExampleBot",one.film,longer) for b in row]
        self.assertEqual(len(buttons),25)
        self.assertEqual(buttons[-1].url,"https://t.me/ExampleBot?start=film_f")
        self.assertEqual(ui.multipart_buttons("",one.film,companions),[])

    def test_dated_archive_slug(self):
        p=parse_filename("the-godfather-part-iii-1990-phonofilm.part02.rar")
        self.assertEqual((normalize(p.title),p.year,p.ext),("the godfather part iii",1990,"SPLIT"))
        p=parse_filename("Interstellar.part01.rar")
        self.assertEqual((p.title,p.year,p.ext),("Interstellar",None,"SPLIT"))
        self.assertIsNone(split_part("The.Godfather.Part.III.mkv"))

    def test_ingestion(self):
        from handlers import _media_of
        doc=N(file_name="Example.2025.mkv.002",mime_type="application/octet-stream")
        self.assertEqual(_media_of(N(document=doc,video=None)),(doc,"split"))
        doc.file_name="unknown.zip"
        self.assertEqual(_media_of(N(document=doc,video=None)),(None,None))
