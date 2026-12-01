"""Hosted ordered transport: synthetic GitHub, no network or real approval."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import fleet_r10_hosted_ordered as ordered

NOW = datetime(2026,11,30,12,tzinfo=timezone.utc)
HEAD = "a"*40
MERGE = "b"*40
TEXT = "# Guide\nOld sentence.\n"


class HostedOrderedTests(unittest.TestCase):
    def setUp(self):
        self.scope = {"schema":scope_contract.SCHEMA,"mission_id":"hosted-order",
            "repository":r1.REPO,"repository_id":r1.REPO_ID,"initial_source_sha":HEAD,
            "created_utc":(NOW-timedelta(minutes=1)).isoformat(),
            "expires_utc":(NOW+timedelta(hours=4)).isoformat(),
            "steps":[{"edit":{"path":"docs/"+name+".md",
                "before_sha256":r1.digest(TEXT.encode()),"old":"Old sentence.",
                "new":"New sentence."},"max_changed_lines":4,"max_patch_bytes":1000}
                for name in ("one","two")]}
        self.pin = scope_contract.scope_digest(self.scope)
        self.comments, self.posts, self.payloads = [], [], []
        self.head = HEAD
        self.merged = False
        for target,name,value in (
            (ordered.grant,"verify_grant",None),(ordered.grant,"read_scope",self.scope),
            (ordered.authority,"grant_provenance",None),
            (ordered.gh,"owner_environment",None),(ordered.gh,"rules",None),
            (ordered.gh,"source_files",None),(ordered.gh,"main_head",None)):
            p = patch.object(target,name,return_value=value)
            mock = p.start()
            self.addCleanup(p.stop)
            if name == "verify_grant":
                self.grant = mock
            elif name == "source_files":
                mock.side_effect = lambda api,task:{task["allowed_paths"][0]:TEXT}
            elif name == "main_head":
                mock.side_effect = lambda api:self.head

    def request(self,path,*,payload=None):
        if payload is None:
            return list(self.comments)
        self.posts.append(path)
        self.payloads.append(payload)
        if path.endswith("/comments"):
            self.comments.append({"user":{"id":ordered.hosted.BOT_ID,
                "login":"github-actions[bot]"},"body":payload["body"]})
            return {"id":len(self.comments)}
        self.assertEqual(path,ordered.hosted.DISPATCH)
        run = 100 + len(self.posts)
        return {"workflow_run_id":run,
            "html_url":f"{ordered.bridge.REPO_URL}/actions/runs/{run}",
            "run_url":f"{ordered.hosted.API_ROOT}/actions/runs/{run}"}

    def verify(self,client,task,run):
        if not self.merged:
            return None
        return {"pr_number":1,"merge_sha":MERGE,"ci_status":"PASSED"}

    def tick(self,enabled=False,standing=False):
        return ordered.advance(self,None,issue=7,run_id=42,control_sha=HEAD,
            pin=self.pin,enabled=enabled,clock=lambda:NOW,verify=self.verify,standing=standing)

    def test_dry_run_then_one_dispatch_then_pending(self):
        self.assertEqual(self.tick()["state"],"ELIGIBLE_NOT_DISPATCHED")
        self.assertEqual(self.posts,[])
        first = self.tick(True)
        self.assertEqual(first["state"],"DISPATCHED_AWAITING_R1_OWNER_REVIEW")
        self.assertEqual(len(self.posts),3)
        self.assertEqual(self.tick(True)["state"],"AWAITING_R1_COMPLETION")
        self.assertEqual(len(self.posts),3)

    def test_verified_merge_advances_to_next_step(self):
        self.tick(True)
        self.merged = True
        self.head = MERGE
        second = self.tick(True)
        self.assertEqual(second["step"],1)
        self.assertEqual(second["state"],"DISPATCHED_AWAITING_R1_OWNER_REVIEW")
        self.assertEqual(len(self.posts),6)

    def test_lost_run_link_never_retries(self):
        self.tick(True)
        self.comments.pop()
        self.assertEqual(self.tick(True)["state"],"HELD_SUBMISSION_UNCERTAIN")
        self.assertEqual(len(self.posts),3)

    def test_revoked_or_changed_source_no_write(self):
        self.grant.side_effect = r1.Held("GRANT_REVOKED")
        with self.assertRaisesRegex(r1.Held,"GRANT_REVOKED"):
            self.tick(True)
        self.grant.side_effect = None
        self.head = MERGE
        with self.assertRaisesRegex(r1.Held,"MISSION_SOURCE_DRIFT"):
            self.tick(True)
        self.assertEqual(self.posts,[])

    def test_duplicate_index_holds(self):
        self.tick(True)
        self.comments.append(self.comments[0])
        with self.assertRaisesRegex(r1.Held,"ORDERED_HOSTED_INDEX_DUPLICATE"):
            self.tick(True)
        self.assertEqual(len(self.posts),3)

    def test_standing_dispatch_is_explicit(self):
        result = self.tick(True,standing=True)
        self.assertEqual(result["state"],"DISPATCHED_STANDING_GRANT")
        self.assertEqual(self.payloads[1]["inputs"]["standing_mission"],"true")

    def test_normal_dispatch_has_no_standing_input(self):
        self.tick(True)
        self.assertNotIn("standing_mission",self.payloads[1]["inputs"])

    def test_diagnostic_never_writes(self):
        phases = []
        result = ordered.advance(self,None,issue=7,run_id=42,control_sha=HEAD,
            pin=self.pin,enabled=False,clock=lambda:NOW,verify=self.verify,
            trace=phases.append,diagnose=True)
        self.assertEqual(result["state"],"READ_ONLY_DIAGNOSTIC_PASSED")
        self.assertEqual(self.posts,[])
        self.assertEqual(phases[-1],"DIAGNOSTIC_COMPLETE")
        with self.assertRaisesRegex(r1.Held,"ORDERED_DIAGNOSTIC_MUST_BE_READ_ONLY"):
            ordered.advance(self,None,issue=7,run_id=42,control_sha=HEAD,
                pin=self.pin,enabled=True,clock=lambda:NOW,diagnose=True)
        self.assertEqual(self.posts,[])

    def test_diagnostic_does_not_leak_exception_text(self):
        self.assertEqual(ordered.safe_reason(
            ordered.bridge.artifacts.CloudReviewHeld("SIGNED_ARTIFACT_HOST_NOT_ALLOWLISTED")),
            "SIGNED_ARTIFACT_HOST_NOT_ALLOWLISTED")
        self.assertEqual(ordered.safe_reason(ValueError("secret input")),"INPUT_VALUE_INVALID")
        self.assertEqual(ordered.safe_reason(r1.Held("signed url?token=secret")),"HELD_UNCLASSIFIED")
