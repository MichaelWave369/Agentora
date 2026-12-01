"""Synthetic GitHub evidence for the read-only standing grant verifier."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import autonomous_mission_authority as auth
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import fleet_r10_hosted_ordered as hosted

NOW = datetime(2026,11,30,12,tzinfo=timezone.utc)
HEAD,MERGE = "a"*40,"b"*40
TEXT = "# Guide\nOld sentence.\n"


class StandingEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.scope = {"schema":scope_contract.SCHEMA,"mission_id":"standing-test",
            "repository":r1.REPO,"repository_id":r1.REPO_ID,"initial_source_sha":HEAD,
            "created_utc":(NOW-timedelta(minutes=2)).isoformat(),
            "expires_utc":(NOW+timedelta(hours=4)).isoformat(),
            "steps":[{"edit":{"path":"docs/"+name+".md",
                "before_sha256":r1.digest(TEXT.encode()),"old":"Old sentence.",
                "new":"New sentence."},"max_changed_lines":4,"max_patch_bytes":1000}
                for name in ("one","two")]}
        self.pin = scope_contract.scope_digest(self.scope)
        self.jobs = [{"name":name,"id":i+1,"run_id":42,"run_attempt":1,
            "head_sha":HEAD,"status":"completed","conclusion":"success",
            "completed_at":NOW.isoformat()} for i,name in enumerate(sorted(auth.GRANT_JOBS))]
        self.archive = self.zip_scope(self.scope)
        self.catalog = {"total_count":1,"artifacts":[{"id":9,"name":"mission-scope-42",
            "expired":False,"size_in_bytes":len(self.archive),
            "digest":"sha256:"+r1.digest(self.archive)}]}
        self.first = self.compile(HEAD,[])
        self.second = self.compile(MERGE,[(0,HEAD,MERGE)])
        self.indexes = {(0,"fence"):(r1.task_digest(self.first),None),
            (0,"run"):(r1.task_digest(self.first),51),
            (1,"fence"):(r1.task_digest(self.second),None),
            (1,"run"):(r1.task_digest(self.second),52)}
        for target,name,value in (
            (auth.grant,"check_run",None),(auth.grant,"verify_grant",{"review":"fixture"}),
            (auth.grant,"read_scope",self.scope),(auth.gh,"source_files",None),
            (auth.gh,"main_head",MERGE),(auth.gh,"run_identity",None),
            (auth.bridge,"job_records",{"plan":{"status":"completed","conclusion":"success"}}),
            (auth.bridge,"frozen_plan",None),(hosted,"read_indexes",self.indexes)):
            mocker = patch.object(target,name,return_value=value)
            mock = mocker.start()
            self.addCleanup(mocker.stop)
            if name == "source_files":
                mock.side_effect = lambda api,task:{task["allowed_paths"][0]:TEXT}

    @staticmethod
    def zip_scope(scope):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream,"w") as archive:
            archive.writestr("mission-scope.json",r1.canonical(scope))
        return stream.getvalue()

    def compile(self,head,history):
        return scope_contract.compile_next(self.scope,pinned_digest=self.pin,
            current_head=head,verified_prior=history,original_text=TEXT,now=NOW)

    def api(self,path):
        if path.endswith("/42/jobs?per_page=20"):
            return {"jobs":self.jobs,"total_count":len(self.jobs)}
        if path.endswith("/42/artifacts?per_page=20"):
            return self.catalog
        if path.endswith("/52"):
            bot = {"id":hosted.hosted.BOT_ID,"type":"Bot","login":"github-actions[bot]"}
            return {"event":"workflow_dispatch","actor":bot,"triggering_actor":bot,
                    "status":"in_progress"}
        raise AssertionError(path)

    def proof(self):
        return auth.grant_provenance(self.api,self.scope,42,HEAD,
                                     download=lambda _:self.archive)

    def active(self,task=None,prior=None):
        return auth.verify_active_task(None,self.api,task or self.second,52,issue=7,
            grant_run=42,control_sha=HEAD,pin=self.pin,download=lambda _:self.archive,
            clock=lambda:NOW,verify_prior=prior or (lambda *_:{"merge_sha":MERGE,
                "pr_number":10,"ci_status":"PASSED"}))

    def test_original_scope_zip_and_jobs(self):
        self.assertEqual(self.proof()["scope_sha256"],self.pin)
        self.jobs[0]["run_attempt"] = 2
        with self.assertRaisesRegex(r1.Held,"MISSION_GRANT_JOB_IDENTITY"):
            self.proof()

    def test_expired_review_and_forged_archive(self):
        self.jobs[1]["completed_at"] = (NOW+timedelta(hours=5)).isoformat()
        with self.assertRaisesRegex(r1.Held,"MISSION_GRANT_JOB_WINDOW"):
            self.proof()
        self.jobs[1]["completed_at"] = NOW.isoformat()
        self.archive = self.zip_scope({"wrong":True})
        with self.assertRaisesRegex(r1.Held,"MISSION_GRANT_ARTIFACT_DIGEST"):
            self.proof()
        self.catalog["artifacts"][0].update(size_in_bytes=len(self.archive),
            digest="sha256:"+r1.digest(self.archive))
        with self.assertRaisesRegex(r1.Held,"MISSION_GRANT_FROZEN_SCOPE_MISMATCH"):
            self.proof()

    def test_exact_second_task_and_no_authority(self):
        result = self.active()
        self.assertEqual(result["step_index"],1)
        self.assertFalse(result["dispatch_authority"])
        self.assertFalse(result["merge_authority"])
        wrong = deepcopy(self.second)
        wrong["human_scope"] = "Unapproved instructions"
        with self.assertRaisesRegex(r1.Held,"MISSION_ACTIVE_TASK_MISMATCH"):
            self.active(task=wrong)

    def test_prior_not_merged_or_missing_link_holds(self):
        with self.assertRaisesRegex(r1.Held,"MISSION_PRIOR_MERGE_REQUIRED"):
            self.active(prior=lambda *_:None)
        del self.indexes[(1,"run")]
        with self.assertRaisesRegex(r1.Held,"MISSION_ACTIVE_INDEX_INVALID"):
            self.active()

    def test_revoked_grant_holds(self):
        auth.grant.verify_grant.side_effect = r1.Held("GRANT_REVOKED")
        with self.assertRaisesRegex(r1.Held,"GRANT_REVOKED"):
            self.active()

    def test_stage_disabled_by_default_and_scope_mismatch(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaisesRegex(r1.Held,"STANDING_EXECUTION_DISABLED"):
                auth.stage_authority(None,self.second,52,MERGE)
        env = {"STANDING_MODE":"true","ORDERED_ENABLED":"true",
               "ORDERED_STANDING_ENABLED":"true"}
        with patch.dict(os.environ,env,clear=True),patch.object(r1,"validate"):
            with self.assertRaisesRegex(r1.Held,"STANDING_CONFIGURATION_INVALID"):
                auth.stage_authority(None,self.second,52,MERGE)

    def test_stage_refuses_mismatched_pin_before_network(self):
        env = {"STANDING_MODE":"true","ORDERED_ENABLED":"true",
            "ORDERED_STANDING_ENABLED":"true","ORDERED_ISSUE":"7",
            "ORDERED_GRANT_RUN":"42","ORDERED_CONTROL_SHA":HEAD,
            "ORDERED_SCOPE_SHA256":"f"*64,"STANDING_READ_TOKEN":"synthetic"}
        with patch.dict(os.environ,env,clear=True),patch.object(r1,"validate"):
            with self.assertRaisesRegex(r1.Held,"STANDING_CONFIGURATION_SCOPE_MISMATCH"):
                auth.stage_authority(None,self.second,52,MERGE)
