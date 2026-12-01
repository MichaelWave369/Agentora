"""Synthetic GitHub records only; no actual owner approval or live dispatch."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import autonomous_mission_grant as grant
import autonomous_mission_scope as mission
import autonomous_turn_contract as r1
import autonomous_turn_github as gh
from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
HEAD, MERGE = "a"*40, "b"*40
TEXT = "# Guide\nOld sentence.\n"


def fixture():
    return {
        "schema": mission.SCHEMA, "mission_id": "docs-mission-test",
        "repository": r1.REPO, "repository_id": r1.REPO_ID,
        "initial_source_sha": HEAD,
        "created_utc": (NOW-timedelta(minutes=1)).isoformat(),
        "expires_utc": (NOW+timedelta(hours=4)).isoformat(),
        "steps": [
            {"edit": {"path": "docs/" + name + ".md",
                      "before_sha256": r1.digest(TEXT.encode()),
                      "old": "Old sentence.", "new": "Clearer sentence."},
             "max_changed_lines": 4, "max_patch_bytes": 1000}
            for name in ("one", "two", "three")
        ],
    }



class GrantTest(unittest.TestCase):
    def setUp(self):
        self.scope = fixture()
        self.pin = mission.scope_digest(self.scope)
        owner = {"id": r1.OWNER_ID, "type": "User"}
        self.rows = {
            gh.BASE: {"id": r1.REPO_ID, "full_name": r1.REPO, "private": False,
                      "archived": False, "default_branch": "main", "owner": owner},
            gh.BASE+"/issues/7": {"number": 7, "user": owner, "state": "open",
                "locked": False, "body": r1.canonical(self.scope).decode(),
                "title": "Autonomous mission: "+self.scope["mission_id"]},
            gh.BASE+"/issues/7/events?per_page=100": [],
            gh.BASE+"/actions/runs/42": {"id": 42, "repository": {"id": r1.REPO_ID},
                "head_sha": HEAD, "head_branch": "main", "path": grant.WORKFLOW,
                "event": "workflow_dispatch", "run_attempt": 1, "actor": owner,
                "triggering_actor": owner, "status": "completed", "conclusion": "success"},
            gh.BASE+"/environments/"+gh.ENVIRONMENT: {"id": 12, "name": gh.ENVIRONMENT,
                "protection_rules": [{"type": "required_reviewers", "reviewers": [
                    {"type": "User", "reviewer": owner}]}]},
            gh.BASE+"/actions/runs/42/approvals": [{"state": "approved", "user": owner,
                "environments": [{"id": 12, "name": gh.ENVIRONMENT}],
                "comment": grant.approval_comment(7, self.scope)}],
        }

    def verify(self, **extra):
        args = dict(issue_number=7, run_id=42, control_sha=HEAD,
                    expected_digest=self.pin, now=NOW)
        args.update(extra)
        return grant.verify_grant(lambda path: deepcopy(self.rows[path]), **args)

    def test_exact_review_observation_not_authority(self):
        result = self.verify()
        self.assertFalse(result["dispatch_authority"])
        self.assertFalse(result["merge_authority"])
        self.assertEqual(result["scope_sha256"], self.pin)

    def test_wrong_digest_and_expiry(self):
        with self.assertRaisesRegex(r1.Held, "GRANT_SCOPE_CHANGED"):
            self.verify(expected_digest="f"*64)
        with self.assertRaisesRegex(r1.Held, "MISSION_EXPIRED"):
            self.verify(now=NOW+timedelta(hours=5))

    def test_reopened_and_incomplete_history(self):
        events = gh.BASE+"/issues/7/events?per_page=100"
        self.rows[events] = [{"event": "closed"}, {"event": "reopened"}]
        with self.assertRaisesRegex(r1.Held, "GRANT_REVOKED"):
            self.verify()
        self.rows[events] = [{"event": "labeled"}]*100
        with self.assertRaisesRegex(r1.Held, "GRANT_EVENT_HISTORY_INCOMPLETE"):
            self.verify()

    def test_forgery_and_duplicate_review(self):
        reviews = self.rows[gh.BASE+"/actions/runs/42/approvals"]
        original = deepcopy(reviews[0])
        reviews[0]["comment"] = "APPROVE " + self.pin
        with self.assertRaisesRegex(r1.Held, "GRANT_EXACT_OWNER_REVIEW_REQUIRED"):
            self.verify()
        reviews[:] = [original, deepcopy(original)]
        with self.assertRaisesRegex(r1.Held, "GRANT_EXACT_OWNER_REVIEW_REQUIRED"):
            self.verify()
        reviews[:] = [original]
        reviews[0]["user"] = {"id": 41898282, "type": "Bot"}
        with self.assertRaisesRegex(r1.Held, "GRANT_EXACT_OWNER_REVIEW_REQUIRED"):
            self.verify()

    def test_wrong_run_and_replay(self):
        run = self.rows[gh.BASE+"/actions/runs/42"]
        run["run_attempt"] = 2
        with self.assertRaisesRegex(r1.Held, "GRANT_RUN_IDENTITY"):
            self.verify()
        run["run_attempt"] = 1
        run["conclusion"] = "failure"
        with self.assertRaisesRegex(r1.Held, "GRANT_RUN_NOT_SUCCESSFUL"):
            self.verify()

    def test_closed_issue_and_edited_scope(self):
        issue = self.rows[gh.BASE+"/issues/7"]
        issue["state"] = "closed"
        with self.assertRaisesRegex(r1.Held, "GRANT_ISSUE_NOT_ACTIVE_OWNER"):
            self.verify()
        issue["state"] = "open"
        self.scope["steps"][0]["edit"]["new"] = "Different text"
        issue["body"] = r1.canonical(self.scope).decode()
        with self.assertRaisesRegex(r1.Held, "GRANT_SCOPE_CHANGED"):
            self.verify()
