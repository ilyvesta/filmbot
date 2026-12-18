import unittest
from film_repair import proposed_prefix_move, target_valid, ensure_target, PREFIX_TITLE_QUERY
from index import film_id
from normalize import normalize
import re

def source(title,year=2018):
    return {"_id":film_id(normalize(title),year),"t":title,"y":year,"n":1}
def file(name,**kw):
    return {"_id":"file","n":name,"x":"MKV","c":-1,"m":1,"z":100,**kw}

class PrefixEvidenceTests(unittest.TestCase):
    def test_prefix_matches_only_removed_header(self):
        for stored,raw,clean,year in [
            ("B The Princess Switch","@I_M_D_B The.Princess.Switch.2018.480p.WEB-DL.mkv","The Princess Switch",2018),
            ("Linkz The Avengers","@MJ_Linkz_The_Avengers_2012_BDRip_Tamil.mkv","The Avengers",2012),
            ("Tamil Demonte Colony","@FBM_Tamil.Demonte.Colony.2015.HDrip.mkv","Demonte Colony",2015),
            ("Channel The Fall","Channel @I_M_D_B The.Fall.2006.720p.BluRay.mkv","The Fall",2006),
        ]:
            a,reason=proposed_prefix_move(source(stored,year),file(raw),{})
            self.assertIsNone(reason)
            self.assertEqual(a["target"],film_id(normalize(clean),year))
            self.assertTrue(a["require_video_evidence"])
            self.assertIsNotNone(re.search(PREFIX_TITLE_QUERY,stored,re.I))
    def test_unproven_or_conflicting_evidence_held(self):
        s=source("B The Princess Switch")
        for row,old in [
            (file("The.Princess.Switch.2018.720p.mkv"),s),
            (file("@Unknown_B_The.Princess.Switch.2018.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2019.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv",cap="A caption"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),source("Wrong Title The Princess Switch")),
            (file("@I_M_D_B The.Princess.Switch.2018.S01E01.720p.mkv"),s),
            (file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),dict(s,locked=True))
        ]:
            self.assertIsNone(proposed_prefix_move(old,row,{})[0])

class Cursor:
    def __init__(self,rows): self.rows=rows
    def limit(self,n): return Cursor(self.rows[:n])
    async def __aiter__(self):
        for row in self.rows: yield row
class Films:
    def __init__(self,d): self.d=d; self.writes=0
    async def find_one(self,q): return self.d
    async def update_one(self,*a,**k): self.writes+=1
class Files:
    def __init__(self,rows): self.rows=rows
    def find(self,*a,**kw): return Cursor(self.rows)

class TargetEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_destination_needs_own_matching_video_and_cannot_be_created(self):
        from types import SimpleNamespace
        s=source("B The Princess Switch")
        a,_=proposed_prefix_move(s,file("@I_M_D_B The.Princess.Switch.2018.720p.mkv"),{})
        f=Films(source("The Princess Switch"))
        db=SimpleNamespace(films=f,files=Files([{"n":"Other Film.2018.720p.mkv"}]))
        self.assertFalse(await target_valid(db,a,require_existing=True))
        with self.assertRaises(RuntimeError): await ensure_target(db,a,1)
        self.assertEqual(f.writes,0)
        db.files=Files([{"n":"The.Princess.Switch.2018.720p.mkv"}])
        self.assertTrue(await target_valid(db,a,require_existing=True))
        await ensure_target(db,a,1)
        self.assertEqual(f.writes,0)
