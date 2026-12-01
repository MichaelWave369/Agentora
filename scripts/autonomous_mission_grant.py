"""Read-only protected owner approval for an ordered documentation mission.

This does not replace R1 authority or enable any dispatch/merge. Consumers must
supply a trusted controller SHA and re-read GitHub at every privileged effect.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import sys

import autonomous_mission_scope as mission
import autonomous_turn_contract as r1
import autonomous_turn_github as gh

WORKFLOW = ".github/workflows/autonomous-mission-grant.yml"


def owner(user):
    return isinstance(user, dict) and user.get("id") == r1.OWNER_ID and user.get("type") == "User"


def positive(value):
    return type(value) is int and value > 0


def read_scope(api, issue_number, now):
    r1.need(positive(issue_number), "GRANT_ISSUE_ID")
    issue = api(gh.BASE + f"/issues/{issue_number}")
    r1.need(issue.get("number") == issue_number and owner(issue.get("user"))
            and issue.get("state") == "open" and "pull_request" not in issue
            and issue.get("locked") is False, "GRANT_ISSUE_NOT_ACTIVE_OWNER")
    scope = mission.validate_scope(r1.parse(issue.get("body")), now)
    r1.need(issue.get("title") == "Autonomous mission: " + scope["mission_id"],
            "GRANT_ISSUE_TITLE")
    # Closing is permanent revocation for this issue, even if reopened.
    # Refuse a full page instead of assuming older events are absent.
    events = api(gh.BASE + f"/issues/{issue_number}/events?per_page=100")
    r1.need(isinstance(events, list) and len(events) < 100
            and all(isinstance(e, dict) and isinstance(e.get("event"), str)
                    for e in events), "GRANT_EVENT_HISTORY_INCOMPLETE")
    r1.need(not any(e["event"] in ("closed", "reopened", "transferred")
                    for e in events), "GRANT_REVOKED")
    return scope


def approval_comment(issue_number, scope):
    return f"APPROVE MISSION {issue_number} {mission.scope_digest(scope)}"


def check_run(api, scope, run_id, control_sha, *, completed):
    r1.need(positive(run_id) and isinstance(control_sha, str)
            and r1.HEX40.fullmatch(control_sha)
            and control_sha == scope["initial_source_sha"], "GRANT_CONTROL_SOURCE")
    run = api(gh.BASE + f"/actions/runs/{run_id}")
    r1.need(run.get("id") == run_id and run.get("repository", {}).get("id") == r1.REPO_ID
            and run.get("head_sha") == control_sha and run.get("head_branch") == "main"
            and run.get("path", "").split("@")[0] == WORKFLOW
            and run.get("event") == "workflow_dispatch"
            and type(run.get("run_attempt")) is int and run["run_attempt"] == 1
            and owner(run.get("actor")) and owner(run.get("triggering_actor")),
            "GRANT_RUN_IDENTITY")
    if completed:
        r1.need(run.get("status") == "completed" and run.get("conclusion") == "success",
                "GRANT_RUN_NOT_SUCCESSFUL")
    else:
        r1.need(run.get("status") == "in_progress", "GRANT_RUN_NOT_ACTIVE")


def verify_grant(api, *, issue_number, run_id, control_sha, expected_digest,
                 now=None, completed=True):
    now = now or datetime.now(timezone.utc)
    gh.identity(api)
    scope = read_scope(api, issue_number, now)
    r1.need(mission.scope_digest(scope) == expected_digest, "GRANT_SCOPE_CHANGED")
    check_run(api, scope, run_id, control_sha, completed=completed)
    environment = gh.owner_environment(api)
    reviews = api(gh.BASE + f"/actions/runs/{run_id}/approvals")
    r1.need(isinstance(reviews, list) and 0 < len(reviews) < 100,
            "GRANT_REVIEW_HISTORY")
    relevant = [review for review in reviews if any(
        e.get("id") == environment["id"] and e.get("name") == gh.ENVIRONMENT
        for e in review.get("environments", []))]
    r1.need(len(relevant) == 1 and relevant[0].get("state") == "approved"
            and owner(relevant[0].get("user"))
            and relevant[0].get("comment") == approval_comment(issue_number, scope),
            "GRANT_EXACT_OWNER_REVIEW_REQUIRED")
    # Check the revocation handle again after the approval read.
    r1.need(mission.scope_digest(read_scope(api, issue_number, now)) == expected_digest,
            "GRANT_SCOPE_CHANGED")
    return {"schema": "agentora.mission-grant-observation.v1",
            "issue_number": issue_number, "run_id": run_id,
            "control_sha": control_sha, "scope_sha256": expected_digest,
            "review_sha256": r1.digest(r1.canonical(relevant[0])),
            "expires_utc": scope["expires_utc"],
            "dispatch_authority": False, "merge_authority": False,
            "status": "OWNER_REVIEW_OBSERVED_NOT_EXECUTION_AUTHORITY"}


def main():
    api = gh.GitHub(os.environ["GH_TOKEN"])
    issue = int(os.environ["MISSION_ISSUE"])
    run = int(os.environ["GITHUB_RUN_ID"])
    sha = os.environ["GITHUB_SHA"]
    now = datetime.now(timezone.utc)
    if sys.argv[1:] == ["plan"]:
        gh.identity(api)
        scope = read_scope(api, issue, now)
        check_run(api, scope, run, sha, completed=False)
        r1.need(gh.main_head(api) == sha, "GRANT_SOURCE_DRIFT")
        gh.owner_environment(api)
        digest = mission.scope_digest(scope)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write("scope_digest=" + digest + "\n")
        # Canonical JSON is reviewed as data, never interpolated into shell.
        Path("mission-scope.json").write_bytes(r1.canonical(scope))
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write("Review mission-scope.json from the plan artifact.\n\n"
                      "Exact protected-environment review comment:\n\n`"
                      + approval_comment(issue, scope) + "`\n")
    elif sys.argv[1:] == ["observe"]:
        r1.need(gh.main_head(api) == sha, "GRANT_SOURCE_DRIFT")
        result = verify_grant(api, issue_number=issue, run_id=run, control_sha=sha,
                              expected_digest=os.environ["SCOPE_DIGEST"],
                              now=now, completed=False)
        Path("mission-grant-observation.json").write_bytes(r1.canonical(result))
    else:
        raise r1.Held("GRANT_COMMAND")


if __name__ == "__main__":
    try:
        main()
    except (r1.Held, ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        print("HELD: " + (str(exc) if isinstance(exc, r1.Held) else "GRANT_INPUT_OR_API_INVALID"))
        sys.exit(1)
