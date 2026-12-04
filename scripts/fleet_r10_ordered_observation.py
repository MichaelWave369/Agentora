"""Read-only ordered mission index snapshot for the PhiMadaPrime office.

Historical scope validation checks shape, NOT live authorization. Never pass
this projection to a dispatcher, publisher, merge gate or grant verifier.
"""
import argparse
from datetime import datetime, timezone
import json
import os
import sys

import autonomous_mission_grant as grant
import autonomous_mission_scope as mission
import autonomous_turn_contract as r1
import fleet_r10_hosted_dispatch as hosted
import fleet_r10_hosted_ordered as ordered


class ReadOnly:
    """Expose GET only to the existing bounded comment reader."""
    def __init__(self, client):
        self._client = client

    def request(self, path):
        return self._client.request(path)


def observe(client, issue_number, pin, *, now=None):
    now = now or datetime.now(timezone.utc)
    r1.need(now.tzinfo is not None, "OBSERVATION_CLOCK_INVALID")
    r1.need(grant.positive(issue_number) and isinstance(pin, str)
            and r1.HEX64.fullmatch(pin), "OBSERVATION_INPUT_INVALID")
    client = ReadOnly(client)
    issue = client.request(f"/issues/{issue_number}")
    r1.need(isinstance(issue, dict) and issue.get("number") == issue_number
            and issue.get("repository_url") == hosted.API_ROOT
            and grant.owner(issue.get("user")) and "pull_request" not in issue
            and issue.get("state") in ("open", "closed"),
            "OBSERVATION_ISSUE_IDENTITY")
    scope = r1.parse(issue.get("body"))
    # Deliberately use the creation time ONLY to validate the historical
    # shape/TTL. Do not call any live grant or effect-time verifier with it.
    created = r1.instant(scope["created_utc"])
    mission.validate_scope(scope, created)
    expires = r1.instant(scope["expires_utc"])
    r1.need(mission.scope_digest(scope) == pin
            and issue.get("title") == "Autonomous mission: " + scope["mission_id"],
            "OBSERVATION_SCOPE_MISMATCH")
    events = client.request(f"/issues/{issue_number}/events?per_page=100")
    r1.need(isinstance(events, list) and len(events) < 100
            and all(isinstance(e, dict) and isinstance(e.get("event"), str)
                    for e in events), "OBSERVATION_EVENT_HISTORY_INCOMPLETE")
    revoked = issue["state"] == "closed" or any(
        e["event"] in ("closed", "reopened", "transferred") for e in events)
    window = ("REVOKED_OBSERVED" if revoked else
              "NOT_YET_OPEN" if now < created else
              "EXPIRED" if now >= expires else "OPEN_WINDOW_UNVERIFIED")
    count = len(scope["steps"])
    indexes = ordered.read_indexes(client, issue_number, pin, count)
    steps, runs = [], set()
    gap = False
    for index in range(count):
        fence = indexes.get((index, "fence"))
        link = indexes.get((index, "run"))
        r1.need(not (gap and (fence or link)), "OBSERVATION_INDEX_GAP")
        r1.need(not link or (fence and fence[0] == link[0]),
                "OBSERVATION_INDEX_MISMATCH")
        run = link[1] if link else None
        r1.need(run is None or run not in runs, "OBSERVATION_DUPLICATE_RUN")
        if run is not None:
            runs.add(run)
        else:
            gap = True
        state = ("RUN_LINK_OBSERVED" if link else
                 "FENCE_WITHOUT_RUN_LINK" if fence else "NO_INDEX_OBSERVED")
        steps.append({"step": index + 1, "index_state": state, "run_id": run})
    return {
        "schema": "agentora.ordered-mission-index.v1",
        "repository": hosted.REPO, "repository_id": hosted.REPO_ID,
        "issue_number": issue_number, "scope_sha256": pin,
        "observed_utc": now.astimezone(timezone.utc).isoformat(),
        "expires_utc": expires.isoformat(), "window_state": window,
        "steps": steps, "linked_steps": len(runs),
        "observation": "INDEX_ONLY_NOT_VERIFIED",
        "dispatch_authority": False, "merge_authority": False,
        "product_verified_complete": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--scope-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        report = observe(hosted.GitHubAPI(os.environ["GITHUB_TOKEN"]),
                         args.issue, args.scope_sha256)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (r1.Held, hosted.Held, ordered.bridge.artifacts.CloudReviewHeld,
            ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        print("ORDERED_INDEX_HELD " + ordered.safe_reason(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
