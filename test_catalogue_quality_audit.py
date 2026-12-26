import unittest
from tools.catalogue_quality_audit import flags,title_groups,sample_group
from index import film_id
from normalize import normalize
import random

def film(t,y,n=1,**kw):return {'_id':film_id(normalize(t),y),'t':t,'y':y,'n':n,**kw}
class QualityAudit(unittest.TestCase):
    def test_flags_do_not_treat_marker_as_proof(self):
        self.assertIn('language_title_marker',flags(film('Hindi Medium',2017)))
        self.assertIn('year_in_title',flags(film('2001 A Space Odyssey',1968)))
        self.assertIn('undated',flags(film('Solaris',None)))
        self.assertIn('technical_title_marker',flags(film('720p Example',2018)))
        self.assertNotIn('identity_key_diff',flags(film('The Thing',1982)))
    def test_distinct_years_not_merged(self):
        rows=[film('The Thing',1982),film('The Thing',2011),film('The Thing',None),film('Other',2011,0)]
        self.assertEqual(len(title_groups(rows)['thing']),3)
        self.assertNotIn('other',title_groups(rows))
    def test_sample_bounded(self):self.assertEqual(len(sample_group(list(range(1000)),random.Random(1))),90)
if __name__=='__main__':unittest.main()
