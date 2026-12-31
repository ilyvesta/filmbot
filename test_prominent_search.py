import unittest
from index import FilmIndex,film_id
from normalize import normalize
from parse import parse_filename,strip_audited_prefix
from film_repair import proposed_prefix_move,proposed_identity_evidence

class ProminentSearch(unittest.TestCase):
    def test_exact_ahead_of_popularity_alias_parts_and_yearless(self):
        ix=FilmIndex()
        correct=ix.add_film("The Dark Knight",2008,file_count=147)
        other=ix.add_film("Batman The Dark Knight",2008,file_count=999,hits=10000)
        ix.add_alias(other.id,"The Dark Knight")
        ix.add_film("The Dark Knight",None,file_count=999,hits=10000)
        ix.add_film("The Dark Knight Rises",2012,file_count=200,hits=10000)
        self.assertEqual(ix.search("The Dark Knight").hits[0].film.id,correct.id)
        self.assertEqual(ix.search("Dark Knight 2008").hits[0].film.id,correct.id)
    def test_orphan_part_does_not_displace_real_related_film(self):
        ix=FilmIndex()
        ix.add_film("Interstellar",2014,file_count=144)
        ix.add_film("Interstellar part15",None,file_count=1,hits=10000)
        ix.add_film("Interstellar Wars",2016,file_count=3)
        self.assertEqual(ix.search("Interstellar").hits[1].film.title,"Interstellar Wars")
        self.assertEqual(ix.search("Interstellar part15").hits[0].film.title,"Interstellar part15")
    def test_trailer_filter_keeps_explicit_and_real_titles(self):
        ix=FilmIndex()
        ix.add_film("Interstellar",2014,file_count=144)
        ix.add_film("Interstellar Movie Official Trailer 135",None,file_count=1)
        ix.add_film("Interstellar Trailer Park",2016,file_count=2)
        self.assertEqual([h.film.title for h in ix.search("Interstellar").hits],["Interstellar","Interstellar Trailer Park"])
        self.assertEqual(ix.search("Interstellar Movie Official Trailer 135").hits[0].film.title,"Interstellar Movie Official Trailer 135")
    def test_identity_year_evidence(self):
        for title,year,raw in [
            ("Interstellar",2014,"Interstellar (Movie 2014).mp4"),
            ("Saving Private Ryan",1998,"Saving Private Ryan (Movie 1998) [HD].mp4"),
            ("The Social Network",2010,"The_Social_Network_@YTSmovies_2010.mp4"),
            ("Titanic",1997,"Titanic (1997 [Tamil+Telugu] 720p BR-Rip 800MB.mkv"),
        ]:
            with self.subTest(raw=raw):
                source={"_id":film_id(normalize(title),None),"t":title,"y":None,"n":1}
                doc={"_id":"f","n":raw,"x":raw.rsplit(".",1)[1],"c":-1,"m":1,"z":100}
                a,reason=proposed_identity_evidence(source,doc,{})
                self.assertIsNone(reason)
                self.assertEqual(a["target"],film_id(normalize(title),year))
                self.assertTrue(a["require_existing"] and a["require_video_evidence"])
                for changed in ({**doc,"n":title+".mp4"},{**doc,"x":"rar"},{**doc,"cap":"Other Movie (2020)"}):
                    self.assertIsNone(proposed_identity_evidence(source,changed,{})[0])
                self.assertIsNone(proposed_identity_evidence({**source,"locked":True},doc,{})[0])
        self.assertEqual(normalize(parse_filename("Movie 43 (2013).mp4").title),"movie 43")
    def test_sequel_and_remake_still_searchable(self):
        ix=FilmIndex()
        for t,y in [("The Godfather",1972),("The Godfather Part II",1974),("The Godfather",1991)]:
            ix.add_film(t,y,file_count=4)
        self.assertEqual(ix.search("The Godfather Part II").hits[0].film.year,1974)
        self.assertEqual(ix.search("The Godfather 1991").hits[0].film.year,1991)
    def test_observed_promos(self):
        for old,raw,title,year in [
            ("HW Interstellar","[TIF].HW.Interstellar.2014.1080p.BluRay.mkv","Interstellar",2014),
            ("MLM The Bourne Supremacy","MLM_The.Bourne.Supremacy.2004.720p.mkv","The Bourne Supremacy",2004),
            ("PM Interstellar","PM_Interstellar_2014_1080p_@PM_HEVC.mkv","Interstellar",2014),
        ]:
            with self.subTest(raw=raw):
                parsed=parse_filename(raw)
                self.assertEqual((normalize(parsed.title),parsed.year),(normalize(title),year))
                source={"_id":film_id(normalize(old),year),"t":old,"y":year,"n":1}
                action,reason=proposed_prefix_move(source,{"_id":"f","n":raw,"x":"mkv","c":-1,"m":1,"z":100},{})
                self.assertIsNone(reason)
                self.assertEqual(action["target"],film_id(normalize(title),year))
    def test_unverified_words_not_stripped(self):
        for raw in ["PM_Narendra_Modi_2019_720p.mkv","HW.Interstellar.2014.720p.mkv","MLM_Story.mkv"]:
            self.assertEqual(strip_audited_prefix(raw),raw)

if __name__=="__main__":unittest.main()
