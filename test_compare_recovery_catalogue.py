import sqlite3
import unittest
from tools.compare_recovery_catalogue import choose_table,compare
class ComparisonTests(unittest.TestCase):
    def test_exact_unique_ids_and_no_assumed_delivery(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("create table films(file_unique_id text)")
            db.executemany("insert into films values (?)",[("a",),("b",),("b",),("c",),("d",),("",),(None,)])
            class Fake:
                def find(self,q,projection):
                    rows={"a":{"_id":"a","source_state":"verified"},"b":{"_id":"b","source_state":"missing","tg_file_id":"saved"},"c":{"_id":"c"}}
                    return [rows[k] for k in q["_id"]["$in"] if k in rows]
            self.assertEqual(compare(db,choose_table(db),Fake(),2),{"last_source_verified":1,"broken_source_saved_id":1,"source_unverified":1,"not_in_current_catalogue":1})
