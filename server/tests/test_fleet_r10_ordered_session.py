"""Synthetic bounded session tests; no network, real grants or sleep."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import fleet_r10_ordered_session as s


def row(state, step=0, run=101):
    return {"state":state,"step":step,"run_id":run}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.time = 0
        self.events = []

    def sleep(self, duration):
        self.time += duration

    def run_session(self, tick):
        return s.session(tick, monotonic=lambda:self.time, sleep=self.sleep,
                         emit=self.events.append)

    def test_three_steps_with_single_supervisor(self):
        done = {"state":s.DONE,"steps":3,"verified_complete":False}
        tick = Mock(side_effect=[
            row("DISPATCHED_STANDING_GRANT"),row("AWAITING_R1_COMPLETION"),
            row("DISPATCHED_STANDING_GRANT",1,102),row("AWAITING_R1_COMPLETION",1,102),
            row("DISPATCHED_STANDING_GRANT",2,103),done])
        self.assertEqual(self.run_session(tick),done)
        self.assertEqual(tick.call_count,6)
        self.assertEqual(self.time,5*s.POLL_SECONDS)

    def test_hold_not_retried(self):
        tick = Mock(return_value={"state":"HELD_SUBMISSION_UNCERTAIN"})
        self.assertEqual(self.run_session(tick)["state"],"HELD_SUBMISSION_UNCERTAIN")
        self.assertEqual(tick.call_count,1)
        self.assertEqual(self.time,0)

    def test_exception_not_retried(self):
        tick = Mock(side_effect=s.r1.Held("MISSION_EXPIRED"))
        with self.assertRaisesRegex(s.r1.Held,"MISSION_EXPIRED"):
            self.run_session(tick)
        self.assertEqual(tick.call_count,1)

    def test_wait_budget(self):
        tick = Mock(return_value=row("AWAITING_R1_COMPLETION"))
        self.assertEqual(self.run_session(tick)["state"],"HELD_SESSION_BUDGET_EXHAUSTED")
        self.assertEqual(tick.call_count,s.MAX_TICKS)

    def test_deadline_before_another_tick(self):
        def tick():
            self.time += s.MAX_SECONDS
            return row("AWAITING_R1_COMPLETION")
        self.assertEqual(self.run_session(tick)["state"],"HELD_SESSION_BUDGET_EXHAUSTED")
        self.assertEqual(len(self.events),1)

    def test_nonstanding_result_holds(self):
        with self.assertRaisesRegex(s.r1.Held,"SESSION_UNEXPECTED_STATE"):
            self.run_session(Mock(return_value=row("DISPATCHED_AWAITING_R1_OWNER_REVIEW")))

    def test_conflicting_run_or_duplicate_dispatch_holds(self):
        for next_row in [row("AWAITING_R1_COMPLETION",0,102),
                         row("DISPATCHED_STANDING_GRANT")]:
            tick=Mock(side_effect=[row("DISPATCHED_STANDING_GRANT"),next_row])
            with self.assertRaisesRegex(s.r1.Held,"SESSION_PROGRESS_CONFLICT"):
                self.run_session(tick)
            self.assertEqual(tick.call_count,2)

    def test_completion_must_be_three_and_not_product_acceptance(self):
        for result in [{"state":s.DONE,"steps":2,"verified_complete":False},
                       {"state":s.DONE,"steps":3,"verified_complete":True}]:
            with self.assertRaisesRegex(s.r1.Held,"SESSION_COMPLETION_SHAPE"):
                self.run_session(Mock(return_value=result))

    def test_cli_refuses_missing_explicit_owner_configuration(self):
        with patch.dict(s.os.environ,{},clear=True), \
                patch.object(s.ordered,"advance") as advance:
            self.assertEqual(s.main(),3)
            advance.assert_not_called()
