"""Pure policy tests; not an authenticated owner grant or live GitHub run."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import autonomous_mission_scope as m
import autonomous_turn_contract as r1

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
HEAD, MERGE = "a"*40, "b"*40
TEXT = "# Guide\nOld sentence.\n"


def fixture():
    return {
        "schema": m.SCHEMA, "mission_id": "docs-mission-test",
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


def compile(scope, **kwargs):
    args = dict(pinned_digest=m.scope_digest(scope), current_head=HEAD,
                verified_prior=[], original_text=TEXT, now=NOW)
    args.update(kwargs)
    return m.compile_next(scope, **args)


class MissionScopeTest(unittest.TestCase):
    def test_ordered_three_steps_and_completion(self):
        s = fixture()
        heads = [HEAD, MERGE, "c"*40, "d"*40]
        history = []
        for i in range(3):
            t = compile(s, current_head=heads[i], verified_prior=history)
            self.assertEqual(t["task_id"], "docs-mission-test-s"+str(i+1))
            self.assertEqual(t["source_sha"], heads[i])
            self.assertEqual(t["edits"], [s["steps"][i]["edit"]])
            self.assertEqual(t["max_repairs"], 0)
            self.assertEqual(t["merge_policy"], "docs")
            self.assertEqual(t["phimada_request_sha256"], m.scope_digest(s))
            self.assertEqual(t, compile(s, current_head=heads[i], verified_prior=history))
            history.append((i, heads[i], heads[i+1]))
        self.assertIsNone(compile(s, current_head=heads[3], verified_prior=history))

    def test_digest_tampering_and_expiry(self):
        s = fixture()
        pin = m.scope_digest(s)
        s["steps"][0]["edit"]["new"] = "Tampered"
        with self.assertRaisesRegex(r1.Held, "MISSION_DIGEST_MISMATCH"):
            compile(s, pinned_digest=pin)
        with self.assertRaisesRegex(r1.Held, "MISSION_EXPIRED"):
            compile(s, now=NOW+timedelta(hours=5))

    def test_drift_and_invalid_history(self):
        s = fixture()
        with self.assertRaisesRegex(r1.Held, "MISSION_SOURCE_DRIFT"):
            compile(s, current_head=MERGE)
        for history in ([(1, HEAD, MERGE)], [(0, MERGE, HEAD)],
                        [(0, HEAD, HEAD)], [(False, HEAD, MERGE)]):
            with self.assertRaisesRegex(r1.Held, "MISSION_HISTORY_CHAIN"):
                compile(s, verified_prior=history)
        with self.assertRaisesRegex(r1.Held, "EDIT_SOURCE_MISMATCH"):
            compile(s, original_text="different")

    def test_paths_budgets_and_scope(self):
        for path in (".github/workflows/ci.yml", "docs/../README.md",
                     "docs/run.py", "README.md"):
            s = fixture()
            s["steps"][0]["edit"]["path"] = path
            with self.assertRaisesRegex(r1.Held, "MISSION_PATH"):
                compile(s)
        s = fixture()
        s["steps"][0]["max_changed_lines"] = 1
        with self.assertRaisesRegex(r1.Held, "FULL_DIFF_BUDGET"):
            compile(s)
        s = fixture()
        s["steps"].append(deepcopy(s["steps"][0]))
        with self.assertRaisesRegex(r1.Held, "MISSION_STEP_COUNT"):
            compile(s)
        s = fixture()
        s["steps"][1]["edit"]["path"] = s["steps"][0]["edit"]["path"]
        with self.assertRaisesRegex(r1.Held, "MISSION_REPEAT_PATH"):
            compile(s)
        s = fixture()
        s["repository_id"] += 1
        with self.assertRaisesRegex(r1.Held, "MISSION_REPOSITORY"):
            compile(s)
