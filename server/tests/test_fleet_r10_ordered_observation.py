"""Synthetic GET-only ordered index projection tests."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import autonomous_mission_scope as mission
import autonomous_turn_contract as r1
import fleet_r10_hosted_dispatch as hosted
import fleet_r10_hosted_ordered as ordered
import fleet_r10_ordered_observation as observation

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


class OrderedObservationTests(unittest.TestCase):
    def setUp(self):
        self.scope = {
            "schema": mission.SCHEMA, "mission_id": "office-test",
            "repository": r1.REPO, "repository_id": r1.REPO_ID,
            "initial_source_sha": "a" * 40,
            "created_utc": NOW.isoformat(),
            "expires_utc": (NOW + timedelta(hours=24)).isoformat(),
            "steps": [{"edit": {"path": "docs/" + name + ".md",
                "before_sha256": r1.digest(b"Old sentence."),
                "old": "Old sentence.", "new": "New sentence."},
                "max_changed_lines": 4, "max_patch_bytes": 1000}
                for name in ("one", "two", "three")],
        }
        self.pin = mission.scope_digest(self.scope)
        self.issue = {"number": 7, "repository_url": hosted.API_ROOT,
            "user": {"id": r1.OWNER_ID, "type": "User"},
            "state": "open", "title": "Autonomous mission: office-test",
            "body": json.dumps(self.scope)}
        self.events, self.comments, self.calls = [], [], []

    def request(self, path):
        # A payload argument would fail: no POST capability in this fixture.
        self.calls.append(path)
        if path == "/issues/7":
            return self.issue
        if path == "/issues/7/events?per_page=100":
            return self.events
        if path == "/issues/7/comments?per_page=100&page=1":
            return self.comments
        raise AssertionError(path)

    def index(self, step, run=None, *, digest="b"*64, bot=True):
        kind = "run" if run is not None else "fence"
        body = ordered.marker(kind, 7, self.pin, step, digest)
        if run is not None:
            body += "\nrun=" + str(run)
        self.comments.append({"user": {
            "id": hosted.BOT_ID if bot else 12,
            "login": "github-actions[bot]" if bot else "other"},
            "body": body})

    def read(self, now=NOW):
        return observation.observe(self, 7, self.pin, now=now)

    def test_expired_two_links_not_two_verified_merges(self):
        self.index(0)
        self.index(0, 101)
        self.index(1)
        self.index(1, 102)
        result = self.read(NOW + timedelta(days=2))
        self.assertEqual(result["window_state"], "EXPIRED")
        self.assertEqual(result["linked_steps"], 2)
        self.assertEqual(result["steps"][2]["index_state"], "NO_INDEX_OBSERVED")
        self.assertEqual(result["observation"], "INDEX_ONLY_NOT_VERIFIED")
        for key in ("dispatch_authority", "merge_authority", "product_verified_complete"):
            self.assertIs(result[key], False)
        self.assertNotIn("Old sentence.", json.dumps(result))

    def test_open_is_not_authorized(self):
        self.assertEqual(self.read()["window_state"], "OPEN_WINDOW_UNVERIFIED")

    def test_exact_expiry(self):
        self.assertEqual(self.read(NOW + timedelta(hours=24))["window_state"], "EXPIRED")

    def test_future_window(self):
        self.assertEqual(self.read(NOW - timedelta(seconds=1))["window_state"], "NOT_YET_OPEN")

    def test_closed_or_reopened_is_revoked(self):
        self.issue["state"] = "closed"
        self.assertEqual(self.read()["window_state"], "REVOKED_OBSERVED")
        self.issue["state"] = "open"
        self.events.append({"event": "reopened"})
        self.assertEqual(self.read()["window_state"], "REVOKED_OBSERVED")

    def test_fence_without_link(self):
        self.index(0)
        self.assertEqual(self.read()["steps"][0]["index_state"], "FENCE_WITHOUT_RUN_LINK")

    def test_untrusted_comment_ignored(self):
        self.index(0, 101, bot=False)
        self.assertEqual(self.read()["linked_steps"], 0)

    def test_duplicate_index_rejected(self):
        self.index(0)
        self.index(0)
        with self.assertRaisesRegex(r1.Held, "ORDERED_HOSTED_INDEX_DUPLICATE"):
            self.read()

    def test_gap_rejected(self):
        self.index(1)
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_INDEX_GAP"):
            self.read()

    def test_run_without_fence_rejected(self):
        self.index(0, 101)
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_INDEX_MISMATCH"):
            self.read()

    def test_mismatched_digest_rejected(self):
        self.index(0)
        self.index(0, 101, digest="c"*64)
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_INDEX_MISMATCH"):
            self.read()

    def test_duplicate_run_rejected(self):
        self.index(0)
        self.index(0, 101)
        self.index(1)
        self.index(1, 101)
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_DUPLICATE_RUN"):
            self.read()

    def test_scope_edit_rejected(self):
        self.scope["steps"][0]["edit"]["new"] = "Different."
        self.issue["body"] = json.dumps(self.scope)
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_SCOPE_MISMATCH"):
            self.read()

    def test_incomplete_event_history_rejected(self):
        self.events = [{"event": "labeled"}] * 100
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_EVENT_HISTORY_INCOMPLETE"):
            self.read()

    def test_wrong_repository_rejected(self):
        self.issue["repository_url"] = "https://example.invalid"
        with self.assertRaisesRegex(r1.Held, "OBSERVATION_ISSUE_IDENTITY"):
            self.read()
