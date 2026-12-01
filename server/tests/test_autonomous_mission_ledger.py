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

    def observation(self, scan=1, event=42):
        return {"schema":"phireponerve.agentora.public-observations.v1",
            "owner":"MichaelWave369","scope":"public_only",
            "source":"PHIREPONERVE_LOCAL_R1","source_scan_id":scan,
            "observed_at":NOW.isoformat(),"public_repo_count":1,
            "repositories":[{"github_id":r1.REPO_ID,"full_name":r1.REPO,
                "archived":False,"source_only":True,"verified_complete":False}],
            "recent_events":[{"id":event,"github_id":r1.REPO_ID,
                "full_name":r1.REPO,"event_type":"first_observed",
                "observed_at":NOW.isoformat()}],
            "source_only":True,"dispatch_authorized":False,
            "merge_authorized":False,"verified_complete":False}

    def use_real_registry(self):
        registry = r9.StewardRegistry(self.path.parent/"stewards.db")
        self.control = r9.MissionControl(registry, LeaseLedger(self.path))
        self.ledger = ordered.OrderedMissionLedger(self.control,self.api,clock=lambda:NOW)
        obs = self.observation()
        registry.ingest(obs,now=NOW)
        return obs

    def test_atomic_advance_and_wait_after_restart(self):
        obs = self.use_real_registry()
        def no_download(_):
            self.fail("No prior merge artifact exists on step one")
        result = self.ledger.advance_once(self.pin,obs,42,download=no_download)
        self.assertEqual(result["ordered_step_index"],0)
        self.assertFalse(result["dispatch_authority"])
        self.assertFalse(result["merge_authority"])
        self.ledger = ordered.OrderedMissionLedger(self.control,self.api,clock=lambda:NOW)
        waiting = self.ledger.advance_once(self.pin,obs,42,download=no_download)
        self.assertEqual(waiting["state"],"WAITING_FOR_EXISTING_R1")
        self.assertEqual(waiting["mission_id"],result["mission_id"])
        with self.control.leases._connection() as db:
            for table in ("r9_missions","r10_r1_turns","r10_event_links","r10_ordered_steps"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],1)

    def test_atomic_rollback_on_link_failure(self):
        import sqlite3
        obs = self.use_real_registry()
        with self.control.leases._transaction() as db:
            db.execute("""CREATE TRIGGER reject_ordered_link BEFORE INSERT ON r10_ordered_steps
                BEGIN SELECT RAISE(ABORT, 'synthetic link failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.advance_once(self.pin,obs,42,download=lambda _: b"")
        with self.control.leases._connection() as db:
            for table in ("r9_missions","r10_r1_turns","r10_event_links","r10_ordered_steps"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)

    def test_local_merged_alone_cannot_advance(self):
        obs = self.use_real_registry()
        result = self.ledger.advance_once(self.pin,obs,42,download=lambda _: b"")
        with self.control.leases._transaction() as db:
            db.execute("""UPDATE r10_r1_turns SET state='MERGED',run_id=11,
                origin='workflow_dispatch',pr_number=12,tested_sha=?,merge_sha=?,ci_status='PASSED'
                WHERE mission_id=?""",("c"*40,MERGE,result["mission_id"]))
            db.execute("UPDATE r9_missions SET state='R1_MERGED' WHERE mission_id=?",
                       (result["mission_id"],))
        self.head = MERGE
        with patch.object(self.ledger,"_verify_prior_merges",
                          side_effect=r1.Held("ORDERED_PRIOR_MERGE_NOT_CORROBORATED")) as readback:
            with self.assertRaisesRegex(r1.Held,"ORDERED_PRIOR_MERGE_NOT_CORROBORATED"):
                self.ledger.advance_once(self.pin,obs,42,download=lambda _: b"")
            readback.assert_called_once()
        with self.control.leases._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM r10_ordered_steps").fetchone()[0],1)

    def test_watcher_admits_once_and_waits_without_dispatch(self):
        import fleet_r10_r1 as bridge
        obs = self.use_real_registry()
        lane = bridge.TurnLane(self.control,self.api,clock=lambda:NOW)
        with patch.object(lane,"snapshot",return_value={}), patch.object(lane,"dispatch") as dispatch:
            result,_ = bridge.ordered_cycle(lane,self.ledger,self.pin,
                collect=lambda:obs,download=lambda _:b"")
            self.assertEqual(result["ordered_step_index"],0)
            waiting,_ = bridge.ordered_cycle(lane,self.ledger,self.pin,
                collect=lambda:self.fail("pending must not scan"),download=lambda _:b"")
            self.assertEqual(waiting["state"],"WAITING_FOR_EXISTING_R1")
            dispatch.assert_not_called()
        with self.control.leases._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM r10_r1_turns").fetchone()[0],1)

    def test_revocation_guard_prevents_post(self):
        import fleet_r10_r1 as bridge
        obs = self.use_real_registry()
        result = self.ledger.advance_once(self.pin,obs,42,download=lambda _:b"")
        lane = bridge.TurnLane(self.control,self.api,clock=lambda:NOW)
        self.verify.side_effect = r1.Held("GRANT_REVOKED")
        with patch.object(gh,"identity"),patch.object(gh,"owner_environment"),patch.object(gh,"rules"):
            lane.dispatch(lane.row(result["mission_id"]),
                lambda:{"id":r1.OWNER_ID,"type":"User"},
                lambda _:self.fail("revoked mission must not dispatch"))
        row = lane.row(result["mission_id"])
        self.assertEqual(row["state"],"HELD")
        self.assertEqual(row["reason"],"GRANT_REVOKED")
        self.assertIsNone(row["origin"])

    def test_waiting_for_event_does_not_dispatch_unrelated_request(self):
        import fleet_r10_r1 as bridge
        obs = self.use_real_registry()
        obs["recent_events"] = []
        obs["source_scan_id"] = 2
        lane = bridge.TurnLane(self.control,self.api,clock=lambda:NOW)
        with patch.object(lane,"row",return_value={"mission_id":"unrelated"}), patch.object(lane,"tick",return_value={}) as tick:
            outcome,_ = bridge.ordered_cycle(lane,self.ledger,self.pin,
                collect=lambda:obs,download=lambda _:b"",
                authenticate=lambda:{},submit=lambda _:self.fail("unrelated dispatch"))
            self.assertEqual(outcome["state"],"WAITING_FOR_UNUSED_REPONERVE_EVENT")
            self.assertIsNone(tick.call_args.kwargs["submit"])
