import unittest
from tools.current_parser_audit import proposal_for_handle,video_target_evidence
from index import film_id
from normalize import normalize

class CurrentAuditTests(unittest.TestCase):
    def test_unknown_handle_requires_exact_same_year_title_suffix(self):
        s={"_id":"source","t":"Example Uploader North Wind","y":2022}
        d={"n":"@Example_Uploader North.Wind.2022.720p.WEBRip.mkv","x":"mkv"}
        a=proposal_for_handle(s,d,{})
        self.assertEqual(a[:3],("example_uploader","North Wind",2022))
        self.assertIsNone(proposal_for_handle({**s,"y":2021},d,{}))
        self.assertIsNone(proposal_for_handle(s,{**d,"x":"srt"},{}))
        self.assertIsNone(proposal_for_handle({**s,"t":"Unrelated"},d,{}))
        self.assertIsNone(proposal_for_handle({**s,"locked":True},d,{}))
        self.assertIsNone(proposal_for_handle(s,{**d,"n":"@Example_Uploader_North_Wind_2022_720p.mkv"},{}))
    def test_known_or_bare_language_not_unknown(self):
        s={"_id":"source","t":"Tamil North Wind","y":2022}
        self.assertIsNone(proposal_for_handle(s,{"n":"@Tamil North.Wind.2022.720p.mkv","x":"mkv"},{}))
        self.assertIsNone(proposal_for_handle(s,{"n":"Tamil.North.Wind.2022.720p.mkv","x":"mkv"},{}))
    def test_target_requires_independent_video_and_matching_year(self):
        s={"t":"North Wind","y":2022,"n":2}
        docs=[{"n":"North.Wind.2022.720p.mkv","x":"mkv"}]
        self.assertTrue(video_target_evidence(s,docs,"North Wind",2022))
        self.assertFalse(video_target_evidence(s,[{**docs[0],"x":"srt"}],"North Wind",2022))
        self.assertFalse(video_target_evidence({**s,"locked":True},docs,"North Wind",2022))
        self.assertFalse(video_target_evidence(s,docs,"North Wind",2021))
