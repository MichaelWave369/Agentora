"""R2 synthetic orchestration; underlying artifact/CI verifiers have own tests."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import fleet_r10_ordered_history as h

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
HEAD = "a" * 40
MERGES = ["b" * 40, "c" * 40]
TESTED = "d" * 40
TEXT = "Old sentence.\n"


class HistoricalTests(unittest.TestCase):
    def setUp(self):
        self.scope = {"schema": h.mission.SCHEMA, "mission_id": "office-history",
            "repository": h.r1.REPO, "repository_id": h.r1.REPO_ID,
            "initial_source_sha": HEAD, "created_utc": NOW.isoformat(),
            "expires_utc": (NOW+timedelta(hours=24)).isoformat(),
            "steps": [{"edit":{"path":"docs/"+n+".md",
                "before_sha256":h.r1.digest(TEXT.encode()), "old":"Old sentence.",
                "new":"New sentence."}, "max_changed_lines":4, "max_patch_bytes":1000}
                for n in ("one","two","three")]}
        self.pin = h.mission.scope_digest(self.scope)
        self.issue = {"number":7, "repository_url":h.hosted.API_ROOT,
            "user":{"id":h.r1.OWNER_ID,"type":"User"}, "state":"open",
            "title":"Autonomous mission: office-history", "body":json.dumps(self.scope)}
        self.comments, self.events = [], []
        self.approved = NOW + timedelta(minutes=1)
        self.authorization = NOW + timedelta(hours=1)
        self.effects = [NOW+timedelta(hours=2), NOW+timedelta(hours=4)]
        self.results = {101:{"pr_number":1,"tested_sha":TESTED,
            "merge_sha":MERGES[0],"ci_status":"PASSED"},
            102:{"pr_number":2,"tested_sha":TESTED,
            "merge_sha":MERGES[1],"ci_status":"PASSED"}}
        history, head = [], HEAD
        for i, rid in enumerate((101,102)):
            task = h.mission.compile_next(self.scope,pinned_digest=self.pin,
                current_head=head,verified_prior=history,original_text=TEXT,now=NOW)
            digest = h.r1.task_digest(task)
            for kind in ("fence","run"):
                body = h.ordered.marker(kind,7,self.pin,i,digest)
                if kind == "run":
                    body += "\nrun="+str(rid)
                self.comments.append({"user":{"id":h.hosted.BOT_ID,
                    "login":"github-actions[bot]"},"body":body})
            history.append((i,head,MERGES[i]))
            head = MERGES[i]
        for target,name,value in (
            (h.gh,"identity",None),(h.gh,"source_files",None),
            (h,"historical_review",None),
            (h.authority,"ordered_completed_result",None),
            (h.bridge,"job_records",None)):
            p = patch.object(target,name,return_value=value)
            mock = p.start()
            self.addCleanup(p.stop)
            if name == "historical_review":
                self.review = mock
                mock.side_effect = lambda *a,**k:(self.approved,"e"*64)
            elif name == "source_files":
                mock.side_effect = lambda api,task:{task["allowed_paths"][0]:TEXT}
            elif name == "ordered_completed_result":
                self.verifier = mock
                mock.side_effect = lambda c,t,r,**k:self.results[r]
            elif name == "job_records":
                mock.side_effect = lambda api,rid,task:{"standing-authorization":{
                    "status":"completed","conclusion":"success","completed_at":
                    (self.authorization+timedelta(hours=2*(rid-101))).isoformat()}}

    def request(self,path):
        if path == "/issues/7":
            return self.issue
        if path == "/issues/7/events?per_page=100":
            return self.events
        if path == "/issues/7/comments?per_page=100&page=1":
            return self.comments
        raise AssertionError(path)

    def api(self,path):
        for i in range(2):
            if path == h.gh.BASE+f"/pulls/{i+1}":
                return {"number":i+1,"merged":True,"merge_commit_sha":MERGES[i],
                    "head":{"sha":TESTED},"merged_at":self.effects[i].isoformat()}
        raise AssertionError(path)

    def read(self):
        return h.reconstruct(self,self.api,issue=7,pin=self.pin,
            grant_run=42,control_sha=HEAD,download=lambda aid:b"",
            now=NOW+timedelta(days=2))

    def test_expired_two_verified_merges(self):
        result = self.read()
        self.assertEqual(result["window_state"],"EXPIRED")
        self.assertEqual(result["corroborated_merges"],2)
        self.assertEqual(result["steps"][2]["evidence_state"],"UNVERIFIED_NO_RUN")
        for key in ("dispatch_authority","merge_authority","product_verified_complete"):
            self.assertIs(result[key],False)
        self.assertEqual(self.verifier.call_count,2)

    def test_revocation_holds_before_replay(self):
        self.events.append({"event":"closed"})
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_REVOCATION"):
            self.read()
        self.verifier.assert_not_called()

    def test_after_expiry_merge_held(self):
        self.effects[1] = NOW+timedelta(hours=24)
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_EFFECT_OUTSIDE_WINDOW"):
            self.read()

    def test_before_grant_authorization_held(self):
        self.approved = NOW+timedelta(hours=2)
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_EFFECT_OUTSIDE_WINDOW"):
            self.read()

    def test_pending_prior_does_not_advance(self):
        self.results[101] = None
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_RUN_CHAIN_GAP"):
            self.read()

    def test_pending_last_is_unverified(self):
        self.results[102] = None
        result = self.read()
        self.assertEqual(result["corroborated_merges"],1)
        self.assertEqual(result["steps"][1]["evidence_state"],"UNVERIFIED_RUN_PENDING")

    def test_digest_mismatch_held(self):
        for i in (0,1):
            body = self.comments[i]["body"]
            digest = body.split("task=")[1].split(" ")[0]
            self.comments[i]["body"] = body.replace(digest,"f"*64)
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_TASK_DIGEST_MISMATCH"):
            self.read()

    def test_readback_change_held(self):
        self.review.side_effect = [(self.approved,"e"*64),(self.approved,"f"*64)]
        with self.assertRaisesRegex(h.r1.Held,"HISTORY_EVIDENCE_CHANGED"):
            self.read()

    def test_no_effect_method_in_verifier(self):
        def attempted_write(c,t,r,**kw):
            kw["api"]("/bad",payload={})
        self.verifier.side_effect = attempted_write
        with self.assertRaises(TypeError):
            self.read()


class ReviewTests(unittest.TestCase):
    def test_exact_historical_review_and_job(self):
        scope = {"created_utc": NOW.isoformat(),
                 "expires_utc": (NOW+timedelta(hours=24)).isoformat()}
        job = {"id":9,"name":"owner-authorization","run_id":42,
            "run_attempt":1,"head_sha":HEAD,"status":"completed","conclusion":"success",
            "completed_at":(NOW+timedelta(minutes=1)).isoformat()}
        review = {"environments":[{"id":4,"name":h.gh.ENVIRONMENT}],
            "user":{"id":h.r1.OWNER_ID,"type":"User"},"state":"approved",
            "comment":h.grant.approval_comment(7,scope)}
        def api(path):
            if path.endswith("/approvals"):
                return [review]
            if path.endswith("/jobs?per_page=20"):
                return {"jobs":[{"name":"plan"},job],"total_count":2}
            raise AssertionError(path)
        with patch.object(h.authority,"grant_provenance",return_value={"owner_job_id":9}), \
                patch.object(h.gh,"owner_environment",return_value={"id":4}):
            stamp,digest = h.historical_review(api,scope,7,42,HEAD,lambda aid:b"")
            self.assertEqual(stamp,NOW+timedelta(minutes=1))
            self.assertEqual(digest,h.r1.digest(h.r1.canonical(review)))
            review["comment"] = "not exact"
            with self.assertRaisesRegex(h.r1.Held,"HISTORY_EXACT_GRANT_REVIEW_REQUIRED"):
                h.historical_review(api,scope,7,42,HEAD,lambda aid:b"")
