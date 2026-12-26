import unittest
from tools.deep_scatter_audit import candidates
from index import film_id
from normalize import normalize

def row(t,y):
    return {"_id":film_id(normalize(t),y),"t":t,"y":y,"n":1}
def file(n):
    return {"n":n,"x":"MKV"}
class JumpCandidates(unittest.TestCase):
    def test_explicit(self):
        self.assertIn(("at_explicit","new_cinebox","Actual Film",2019,film_id("actual film",2019)), candidates(row("New Cinebox Actual Film",2019),file("@new_cinebox Actual Film 2019 720p.mkv"),{}))
    def test_ambiguous_underscore_is_review_only(self):
        c=candidates(row("Fake Handle Actual Film",2019),file("@fake_handle_Actual_Film_2019_720p.mkv"),{})
        self.assertTrue(any(x[:2]==("at_underscore","fake_handle") for x in c))
    def test_bare_label_not_general_stopword(self):
        self.assertFalse(candidates(row("The Film",2019),file("The_Film_2019_720p.mkv"),{}))
        c=candidates(row("ZQ Actual Film",2019),file("ZQ_Actual_Film_2019_720p.mkv"),{})
        self.assertTrue(any(x[:2]==("bare_delimited","zq") for x in c))
    def test_known_prefix_and_locks_and_wrong_year(self):
        self.assertFalse(candidates(row("GC Actual Film",2019),file("GC_Actual_Film_2019_720p.mkv"),{}))
        self.assertFalse(candidates(dict(row("New Cinebox Actual Film",2019),locked=True),file("@new_cinebox Actual Film 2019 720p.mkv"),{}))
        self.assertFalse(candidates(row("New Cinebox Actual Film",2020),file("@new_cinebox Actual Film 2019 720p.mkv"),{}))

    def test_new_domain_and_unicode_candidates_are_review_only(self):
        c=candidates(row("www newcinema example Actual Film",2019),file("www_newcinema_example_Actual_Film_2019_720p.mkv"),{})
        self.assertTrue(any(x[:2]==("encoded_domain","www_newcinema_example") for x in c))
        c=candidates(row("Tg NewCinema Actual Film",2019),file("Tg @NewCinema Actual Film 2019 720p.mkv"),{})
        self.assertTrue(any(x[:2]==("tagged_header","tg @newcinema") for x in c))
