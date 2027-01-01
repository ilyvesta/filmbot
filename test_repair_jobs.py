import asyncio
import tempfile
from pathlib import Path
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
import repair_jobs as jobs

T="a"*16
R="b"*32

class Contract(unittest.TestCase):
    def test_preview_cannot_replace_unfinished_plan(self):
        job={"action":"preview","scope":"prominent-promos","token":""}
        self.assertEqual(jobs.prepare_call(job,None),["prominent-promos"])
        for status in ("preview","applying","paused","scanning","scan_paused"):
            with self.subTest(status=status),self.assertRaises(ValueError):
                jobs.prepare_call(job,{"status":status,"token":T})
        self.assertEqual(jobs.prepare_call(job,{"status":"complete","token":T}),["prominent-promos"])
    def test_multipart_scope_requires_preview_approval(self):
        self.assertEqual(jobs.prepare_call({"action":"preview","scope":"multipart-archives","token":""},None),["multipart-archives"])
        with self.assertRaises(ValueError):
            jobs.prepare_call({"action":"apply","scope":"multipart-archives","token":""},None)
    def test_reviewed_catalogue_scope_requires_approval(self):
        self.assertEqual(jobs.prepare_call({"action":"preview","scope":"reviewed-catalogue","token":""},None),["reviewed-catalogue"])
        with self.assertRaises(ValueError):jobs.prepare_call({"action":"apply","scope":"reviewed-catalogue","token":""},None)
    def test_identity_scope_is_exact_and_bounded(self):
        ids=["a"*10,"b"*10]
        self.assertEqual(jobs.prepare_call({"action":"preview","scope":"identity-evidence","sources":ids},None),["identity-evidence",*ids])
        for bad in ([],["a"*10]*2,[".*"],"a"*10,["abc"]):
            with self.assertRaises(ValueError):
                jobs.validate("preview","identity-evidence","",bad)
        with self.assertRaises(ValueError):
            jobs.validate("preview","all","",ids)
        with self.assertRaises(ValueError):
            jobs.validate("apply","identity-evidence",T,ids)
    def test_approval_is_token_and_state_bound(self):
        p={"token":T,"status":"preview","proposed":2,"pending":False}
        job={"action":"apply","token":T}
        self.assertEqual(jobs.prepare_call(job,p),["apply",T])
        for wrong in ({**p,"token":"c"*16},{**p,"status":"applying"},{**p,"proposed":0},{**p,"pending":True}):
            with self.assertRaises(ValueError):
                jobs.prepare_call(job,wrong)
        with self.assertRaises(ValueError):
            jobs.prepare_call({"action":"apply","token":""},p)
    def test_resume_and_discard(self):
        self.assertEqual(jobs.prepare_call({"action":"resume","token":T},{"token":T,"status":"applying","pending":True}),["resume"])
        with self.assertRaises(ValueError):
            jobs.prepare_call({"action":"discard","token":T},{"token":T,"status":"applying","pending":True})
    def test_summary_does_not_leak_evidence(self):
        p={"token":T,"status":"preview","groups":[{"uid":"private"}],"config":"secret","scope":"all"}
        self.assertEqual(jobs.plan_summary(p),{"token":T,"status":"preview","scope":"all"})
    def test_completion_requires_same_plan_or_new_preview(self):
        p={"token":T,"status":"preview"}
        self.assertFalse(jobs.success("preview",p,p))
        self.assertTrue(jobs.success("preview",p,{"token":"c"*16,"status":"preview"}))
        self.assertFalse(jobs.success("apply",p,{"token":"c"*16,"status":"complete"}))
        self.assertTrue(jobs.success("apply",p,{"token":T,"status":"complete"}))
    def test_engine_version_is_stable(self):
        self.assertEqual(jobs.engine_version(),jobs.engine_version())
        self.assertEqual(len(jobs.engine_version()),64)

class CommittedRequest(unittest.TestCase):
    def test_only_approved_fields_and_actions(self):
        from tools.repair_workflow import committed_request
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"request.json"
            p.write_text('{"action":"preview","scope":"prominent-promos"}')
            self.assertEqual(committed_request(p,"a"*40),("preview","prominent-promos","","a"*32,[]))
            p.write_text('{"action":"preview","scope":"identity-evidence","sources":["aaaaaaaaaa"]}')
            self.assertEqual(committed_request(p,"a"*40),("preview","identity-evidence","","a"*32,["aaaaaaaaaa"]))
            for raw in ('{"action":"apply"}','{"action":"shell"}','{"action":"preview","scope":"all","command":"x"}'):
                p.write_text(raw)
                with self.assertRaises(ValueError):
                    committed_request(p,"a"*40)

class Execution(unittest.IsolatedAsyncioTestCase):
    def setup_job(self,engine=None,claimed=True):
        job={"request":R,"action":"preview","scope":"prominent-promos",
             "token":"","engine":engine or jobs.engine_version()}
        settings=SimpleNamespace(update_one=AsyncMock(return_value=SimpleNamespace(modified_count=int(claimed))))
        ctx=SimpleNamespace(store=SimpleNamespace(db=SimpleNamespace(settings=settings)),maintenance=None)
        return job,ctx,settings
    async def test_claim_then_use_existing_command_with_expected_state(self):
        job,ctx,settings=self.setup_job()
        before={"token":T,"status":"complete"}
        after={"token":"c"*16,"status":"preview","proposed":3}
        with patch("film_repair.state",AsyncMock(side_effect=[before,after])),patch("film_repair.command",AsyncMock()) as command:
            await jobs.execute(ctx,None,job)
            command.assert_awaited_once()
            self.assertEqual(command.await_args.kwargs["expected_plan"],(T,"complete"))
            self.assertEqual(command.await_args.args[2],["prominent-promos"])
        self.assertEqual(settings.update_one.await_args.args[1]["$set"]["status"],"complete")
        self.assertEqual(settings.update_one.await_args.args[1]["$set"]["plan"]["proposed"],3)
    async def test_wrong_deployment_no_command(self):
        job,ctx,settings=self.setup_job(engine="wrong")
        with patch("film_repair.command",AsyncMock()) as command:
            await jobs.execute(ctx,None,job)
            command.assert_not_awaited()
        self.assertEqual(settings.update_one.await_args.args[1]["$set"]["status"],"failed")
    async def test_missing_claim_no_command(self):
        job,ctx,settings=self.setup_job(claimed=False)
        with patch("film_repair.command",AsyncMock()) as command:
            await jobs.execute(ctx,None,job)
            command.assert_not_awaited()
        self.assertEqual(settings.update_one.await_count,1)
    async def test_stale_plan_guard_in_command(self):
        import film_repair,stub_pyrogram
        stub_pyrogram.install()
        ctx=SimpleNamespace(store=SimpleNamespace(db=object()))
        say=AsyncMock()
        with patch("film_repair.state",AsyncMock(return_value={"token":"c"*16,"status":"preview"})):
            await film_repair.command(ctx,None,["prominent-promos"],say,expected_plan=(T,"complete"))
        self.assertIn("changed",say.await_args.args[0])

if __name__=="__main__":
    unittest.main()
