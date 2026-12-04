"""Opt-in bounded supervisor for the existing hosted ordered standing lane.

No new authorization, dispatch implementation, scheduler or recovery path.
A tick reuses advance(), which revalidates live grant and original evidence.
Stop on any exception or uncertain result; never retry an effect.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import autonomous_turn_contract as r1
import fleet_r10_hosted_ordered as ordered

MAX_SECONDS = 45 * 60
MAX_TICKS = 36
POLL_SECONDS = 60
WAIT_STATES = {"DISPATCHED_STANDING_GRANT", "AWAITING_R1_COMPLETION"}
DONE = "ALL_ORDERED_R1_MERGES_CORROBORATED"


def session(tick, *, monotonic=time.monotonic, sleep=time.sleep,
            emit=lambda result: None):
    deadline = monotonic() + MAX_SECONDS
    last = None
    for attempt in range(MAX_TICKS):
        if monotonic() >= deadline:
            break
        result = tick()
        emit(result)
        state = result["state"]
        if state == DONE:
            r1.need(result.get("steps") == 3 and result.get("verified_complete") is False,
                    "SESSION_COMPLETION_SHAPE")
            return result
        if state.startswith("HELD"):
            return result
        r1.need(state in WAIT_STATES and type(result.get("step")) is int
                and 0 <= result["step"] < 3
                and ordered.bridge.positive(result.get("run_id")),
                "SESSION_UNEXPECTED_STATE")
        position = (result["step"], result["run_id"])
        if last is not None:
            r1.need(position[0] >= last[0] and
                    (position[0] != last[0] or position[1] == last[1]) and
                    not (state == "DISPATCHED_STANDING_GRANT" and position == last),
                    "SESSION_PROGRESS_CONFLICT")
        last = position
        if attempt + 1 >= MAX_TICKS or monotonic() + POLL_SECONDS >= deadline:
            break
        sleep(POLL_SECONDS)
    return {"state":"HELD_SESSION_BUDGET_EXHAUSTED", "verified_complete":False}


def main():
    try:
        r1.need(os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and os.getenv("GITHUB_ACTOR_ID") == str(r1.OWNER_ID)
                and os.getenv("GITHUB_REF") == "refs/heads/main"
                and os.getenv("GITHUB_REPOSITORY") == r1.REPO
                and all(os.getenv(key) == "true" for key in (
                    "ORDERED_ENABLED", "ORDERED_STANDING_ENABLED",
                    "ORDERED_MANUAL_SESSION_ONLY")),
                "SESSION_EXPLICIT_OWNER_CONFIGURATION_REQUIRED")
        token = os.environ["GITHUB_TOKEN"]
        issue, run_id = int(os.environ["ORDERED_ISSUE"]), int(os.environ["ORDERED_GRANT_RUN"])
        control_sha, pin = os.environ["ORDERED_CONTROL_SHA"], os.environ["ORDERED_SCOPE_SHA256"]
        client, api = ordered.hosted.GitHubAPI(token), ordered.gh.GitHub(token)

        def tick():
            scope = ordered.grant.read_scope(api, issue, datetime.now(timezone.utc))
            r1.need(len(scope["steps"]) == 3 and ordered.scope_contract.scope_digest(scope) == pin,
                    "SESSION_THREE_PINNED_STEPS_REQUIRED")
            return ordered.advance(client, api, issue=issue, run_id=run_id,
                control_sha=control_sha, pin=pin, enabled=True, standing=True,
                trace=lambda phase: print("ORDERED_HOSTED_PHASE "+phase, flush=True))

        result = session(tick, emit=lambda row: print(json.dumps(row, sort_keys=True), flush=True))
        print(json.dumps({"session_result":result}, sort_keys=True), flush=True)
        return 0 if result["state"] == DONE else 3
    except (r1.Held, ordered.hosted.Held, ordered.bridge.artifacts.CloudReviewHeld,
            ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        print("ORDERED_SESSION_HELD "+ordered.safe_reason(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
