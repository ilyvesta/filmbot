import unittest
from index import FilmIndex
from catalogue_visibility import load_rules

class CatalogueVisibility(unittest.TestCase):
    def test_reviewed_manifest_and_reversible_visibility(self):
        ix=FilmIndex(); rules=load_rules()
        r=next(v for v in rules.values() if v['title']=='Interstellar' and v['year'] is None)
        ix.add_films([(r['title'],r['year'],7,0,(),r['source']),
                      (r['target_title'],r['target_year'],161,0,(),r['target'])])
        legitimate=ix.add_film('Interstellar',2010,file_count=3)
        ix.set_visibility_rules(rules)
        self.assertEqual(ix.hidden_ids(),[r['source']])
        self.assertIsNone(ix.get(r['source']))
        self.assertEqual({h.film.id for h in ix.search('Interstellar').hits},{legitimate.id,r['target']})
        self.assertNotIn(r['source'],[f.id for f in ix.exact_titles('Interstellar')])
        ix.add_films([(r['title'],r['year'],1,0,(),r['source'])])
        self.assertFalse(ix.is_suppressed(r['source']))
        ix.refresh_film(r['source'],r['title'],None,27,0,())
        self.assertFalse(ix.is_suppressed(r['source']))
        ix.refresh_film(r['source'],r['title'],None,7,0,())
        self.assertTrue(ix.is_suppressed(r['source']))
        ix.refresh_film(r['target'],r['target_title'],r['target_year'],2,0,())
        self.assertFalse(ix.is_suppressed(r['source']))
        self.assertIsNotNone(ix.get(r['source']))
        ix.refresh_film(r['target'],r['target_title'],r['target_year'],161,0,())
        ix.refresh_film(r['source'],'Reclassified film',2020,3,0,())
        self.assertFalse(ix.is_suppressed(r['source']))
    def test_exact_reviewed_alias_search_reaches_live_canonical(self):
        ix=FilmIndex();rules=load_rules();r=rules["056fb8cfbf"]
        ix.add_films([(r["title"],r["year"],1,0,(),r["source"]),
                      (r["target_title"],r["target_year"],100,0,(),r["target"])])
        ix.set_visibility_rules(rules)
        self.assertEqual([h.film.id for h in ix.search(r["title"]).hits],[r["target"]])
        self.assertIsNone(ix.get(r["source"]))
        self.assertEqual(ix.get(r["source"],include_hidden=True).id,r["source"])
        ix.refresh_film(r["target"],r["target_title"],r["target_year"],9,0,())
        self.assertEqual([h.film.id for h in ix.search(r["title"]).hits],[r["source"]])

    def test_manifest_has_no_hidden_targets(self):
        rules=load_rules()
        self.assertGreaterEqual(len(rules),80)
        self.assertTrue(all(r['target'] not in rules for r in rules.values()))
        self.assertTrue(all(type(r.get('max_source_files')) is int and r['max_source_files']>0 for r in rules.values()))

if __name__=='__main__':unittest.main()

class NonfilmVisibility(unittest.TestCase):
    def test_dragon_ball_episode_hidden_without_redirect_and_growth_restored(self):
        from catalogue_visibility import load_nonfilm_rules
        rules=load_nonfilm_rules();r=next(v for v in rules.values() if v['title']=='Dragon Ball Super 86')
        ix=FilmIndex()
        ix.add_films([(r['title'],r['year'],r['max_source_files'],0,(),r['source'])])
        movie=ix.add_film('Dragon Ball Super Broly',2018,file_count=26)
        ix.set_visibility_rules({},nonfilm=rules)
        self.assertTrue(ix.is_suppressed(r['source']))
        self.assertNotIn(r['source'],[x.film.id for x in ix.search('Dragon Ball').hits])
        self.assertNotIn(r['source'],[x.film.id for x in ix.search(r['title']).hits])
        self.assertEqual(ix.get(r['source'],include_hidden=True).id,r['source'])
        self.assertIsNotNone(ix.get(movie.id))
        ix.refresh_film(r['source'],r['title'],r['year'],r['max_source_files']+1,0,())
        self.assertFalse(ix.is_suppressed(r['source']))
