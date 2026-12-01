"""Real SQLite restart tests; GitHub and R10 merge records are synthetic."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import base64
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import autonomous_mission_ledger as ordered
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import autonomous_turn_github as gh
import fleet_r9_mission_control as r9
from fleet_r04_leases import LeaseLedger

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
HEAD, MERGE = "a"*40, "b"*40
TEXT = "# Guide\nOld sentence.\n"


class OrderedLedgerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"leases.db"
        self.head = HEAD
        self.scope = {
            "schema": scope_contract.SCHEMA, "mission_id": "ordered-test",
            "repository": r1.REPO, "repository_id": r1.REPO_ID,
            "initial_source_sha": HEAD,
            "created_utc": (NOW-timedelta(minutes=1)).isoformat(),
            "expires_utc": (NOW+timedelta(hours=4)).isoformat(),
            "steps": [{"edit": {"path": "docs/"+name+".md",
                "before_sha256": r1.digest(TEXT.encode()), "old": "Old sentence.",
                "new": "New sentence."}, "max_changed_lines": 4,
                "max_patch_bytes": 1000} for name in ("one","two","three")]}
        self.grant = patch.object(ordered.grant, "verify_grant", return_value={})
        self.verify = self.grant.start()
        self.addCleanup(self.grant.stop)
        self.restart()
        self.pin = self.ledger.register(self.scope, issue_number=7, grant_run=42,
                                        control_sha=HEAD)

    def restart(self):
        self.control = r9.MissionControl(SimpleNamespace(), LeaseLedger(self.path))
        self.ledger = ordered.OrderedMissionLedger(self.control,self.api,clock=lambda: NOW)

    def api(self,path):
        if path == gh.BASE+"/git/ref/heads/main":
            return {"object": {"sha": self.head}}
        if path.startswith(gh.BASE+"/contents/docs/"):
            return {"type": "file", "encoding": "base64", "size": len(TEXT.encode()),
                    "content": base64.b64encode(TEXT.encode()).decode()}
        raise AssertionError(path)

    def admit(self, task, mid="existing-r9-one"):
        # Fixture for the actual R9/R10 admission rows, not a live dispatch.
        with self.control.leases._transaction() as db:
            db.execute("""INSERT INTO r9_missions
                (mission_id,github_id,repository,source_sha,intake_digest,kind,
                 policy,state,created_ms,updated_ms) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (mid,r1.REPO_ID,r1.REPO,task["source_sha"],r1.task_digest(task),
                 r9.KIND_R1,r9.R1_POLICY,"QUEUED",1,1))
            db.execute("""INSERT INTO r10_r1_turns
                (mission_id,task_id,task_json,expires_utc,state) VALUES (?,?,?,?,?)""",
                (mid,task["task_id"],r1.canonical(task).decode(),
                 task["expires_utc"],"REQUESTED"))

    def test_restart_duplicate_and_advance(self):
        first = self.ledger.prepare_next(self.pin)
        self.admit(first)
        result = self.ledger.link_admitted(self.pin,"existing-r9-one")
        self.assertFalse(result["dispatch_authority"])
        self.restart()
        with self.assertRaisesRegex(r1.Held,"ORDERED_PREVIOUS_STEP_UNRESOLVED"):
            self.ledger.link_admitted(self.pin,"existing-r9-one")
        with self.control.leases._transaction() as db:
            db.execute("""UPDATE r10_r1_turns SET state='MERGED',run_id=11,
                pr_number=12,tested_sha=?,merge_sha=?,ci_status='PASSED'
                WHERE mission_id='existing-r9-one'""",("c"*40,MERGE))
            db.execute("UPDATE r9_missions SET state='R1_MERGED' WHERE mission_id='existing-r9-one'")
        self.head = MERGE
        self.restart()
        second = self.ledger.prepare_next(self.pin)
        self.assertEqual(second["source_sha"],MERGE)
        self.assertEqual(second["task_id"],"ordered-test-s2")

    def test_revoked_grant_and_source_drift(self):
        self.verify.side_effect = r1.Held("GRANT_REVOKED")
        with self.assertRaisesRegex(r1.Held,"GRANT_REVOKED"):
            self.ledger.prepare_next(self.pin)
        self.verify.side_effect = None
        self.head = MERGE
        with self.assertRaisesRegex(r1.Held,"MISSION_SOURCE_DRIFT"):
            self.ledger.prepare_next(self.pin)

    def test_conflicting_registration_and_wrong_task(self):
        self.assertEqual(self.pin,self.ledger.register(self.scope,issue_number=7,
                         grant_run=42,control_sha=HEAD))
        with self.assertRaisesRegex(r1.Held,"ORDERED_MISSION_REPLAY_CONFLICT"):
            self.ledger.register(self.scope,issue_number=8,grant_run=43,control_sha=HEAD)
        task = self.ledger.prepare_next(self.pin)
        task["human_scope"] = "Other scope"
        self.admit(task)
        with self.assertRaisesRegex(r1.Held,"ORDERED_ADMISSION_MISMATCH"):
            self.ledger.link_admitted(self.pin,"existing-r9-one")
        with self.control.leases._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM r10_ordered_steps").fetchone()[0],0)
