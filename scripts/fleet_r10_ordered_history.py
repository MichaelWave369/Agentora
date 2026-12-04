"""Historical, read-only reconstruction of an ordered R1 mission prefix.

Not a live grant check; never consumed by execution, publisher or merge gates.
An expired scope may explain past effects but cannot authorize new ones.
"""
import argparse
from datetime import datetime, timezone
import json
import os
import sys

import autonomous_mission_authority as authority
import autonomous_mission_grant as grant
import autonomous_mission_scope as mission
import autonomous_turn_contract as r1
import autonomous_turn_github as gh
import fleet_r10_hosted_dispatch as hosted
import fleet_r10_hosted_ordered as ordered
import fleet_r10_ordered_observation as index_view
import fleet_r10_r1 as bridge


def historical_review(api, scope, issue, grant_run, control_sha, download):
    """Check original grant jobs, frozen bytes and exact protected review.

    Do not call verify_grant with a backdated clock. No current grant status
    is implied by this historical evidence. Current environment identity is
    intentionally required; changed/unavailable settings may cause a HOLD.
    """
    proof = authority.grant_provenance(
        api, scope, grant_run, control_sha, download=download)
    environment = gh.owner_environment(api)
    reviews = api(gh.BASE + f"/actions/runs/{grant_run}/approvals")
    r1.need(isinstance(reviews, list) and 0 < len(reviews) < 100,
            "HISTORY_REVIEW_LIST")
    relevant = [review for review in reviews if any(
        e.get("id") == environment["id"] and e.get("name") == gh.ENVIRONMENT
        for e in review.get("environments", []))]
    r1.need(len(relevant) == 1 and relevant[0].get("state") == "approved"
            and grant.owner(relevant[0].get("user"))
            and relevant[0].get("comment") == grant.approval_comment(issue, scope),
            "HISTORY_EXACT_GRANT_REVIEW_REQUIRED")
    rows = api(f"{bridge.RUNS}/{grant_run}/jobs?per_page=20")
    jobs = rows.get("jobs")
    r1.need(isinstance(jobs, list) and len(jobs) == rows.get("total_count") == 2,
            "HISTORY_GRANT_JOB_LIST")
    matches = [j for j in jobs if j.get("id") == proof["owner_job_id"]
               and j.get("name") == "owner-authorization"
               and j.get("run_id") == grant_run and j.get("run_attempt") == 1
               and j.get("head_sha") == control_sha
               and j.get("status") == "completed" and j.get("conclusion") == "success"]
    r1.need(len(matches) == 1, "HISTORY_GRANT_JOB_CHANGED")
    approved_at = r1.instant(matches[0]["completed_at"])
    r1.need(r1.instant(scope["created_utc"]) <= approved_at <
            r1.instant(scope["expires_utc"]), "HISTORY_GRANT_WINDOW")
    return approved_at, r1.digest(r1.canonical(relevant[0]))


def reconstruct(client, api, *, issue, pin, grant_run, control_sha, download, now=None):
    now = now or datetime.now(timezone.utc)
    # No payload or method parameters are exposed to any verifier.
    read_client = index_view.ReadOnly(client)
    def get(path):
        return api(path)

    gh.identity(get)
    snapshot = index_view.observe(read_client, issue, pin, now=now)
    # R2 deliberately holds revoked/closed histories rather than infer
    # ordering of revocation and effects. R1 index-only viewing still works.
    r1.need(snapshot["window_state"] in ("EXPIRED", "OPEN_WINDOW_UNVERIFIED"),
            "HISTORY_REVOCATION_OR_WINDOW_UNSUPPORTED")
    raw = read_client.request(f"/issues/{issue}")
    scope = r1.parse(raw["body"])
    created = r1.instant(scope["created_utc"])
    expires = r1.instant(scope["expires_utc"])
    mission.validate_scope(scope, created)
    r1.need(mission.scope_digest(scope) == pin
            and scope["initial_source_sha"] == control_sha
            and grant.positive(grant_run), "HISTORY_SCOPE_PIN")
    indexes = ordered.read_indexes(read_client, issue, pin, len(scope["steps"]))
    approved_at, review_digest = historical_review(
        get, scope, issue, grant_run, control_sha, download)
    r1.need(approved_at <= now, "HISTORY_GRANT_IN_FUTURE")
    head, history, seen = control_sha, [], {grant_run}
    steps = []
    previous_effect = approved_at
    for index, step in enumerate(scope["steps"]):
        fence, link = indexes.get((index, "fence")), indexes.get((index, "run"))
        indexed = snapshot["steps"][index]
        r1.need(indexed["run_id"] == (link[1] if link else None)
                and indexed["index_state"] == ("RUN_LINK_OBSERVED" if link else
                    "FENCE_WITHOUT_RUN_LINK" if fence else "NO_INDEX_OBSERVED"),
                "HISTORY_INDEX_CHANGED")
        if not link:
            steps.append({**indexed, "evidence_state": "UNVERIFIED_NO_RUN",
                          "pr_number": None, "tested_sha": None, "merge_sha": None})
            continue
        r1.need(len(history) == index and link[1] not in seen,
                "HISTORY_RUN_CHAIN_GAP")
        rid = link[1]
        seen.add(rid)
        path = step["edit"]["path"]
        source = gh.source_files(get, {"source_sha": head, "allowed_paths": [path]})[path]
        # Historical timestamp is used ONLY in the pure compiler to reproduce
        # the original exact task bytes. Never passed to live authorization.
        task = mission.compile_next(scope, pinned_digest=pin, current_head=head,
            verified_prior=history, original_text=source, now=created)
        digest = r1.task_digest(task)
        r1.need(fence == (digest, None) and link[0] == digest,
                "HISTORY_TASK_DIGEST_MISMATCH")
        result = authority.ordered_completed_result(
            read_client, task, rid, api=get, pin=pin, download=download)
        if result is None:
            steps.append({**indexed, "evidence_state": "UNVERIFIED_RUN_PENDING",
                          "pr_number": None, "tested_sha": None, "merge_sha": None})
            continue
        jobs = bridge.job_records(get, rid, task)
        name = ("standing-authorization" if bridge.job_passed(jobs, "standing-authorization")
                else "owner-authorization")
        r1.need(bridge.job_passed(jobs, name), "HISTORY_AUTH_JOB_REQUIRED")
        stamp = r1.instant(jobs[name]["completed_at"])
        number, tested, merged = (result.get("pr_number"), result.get("tested_sha"),
                                  result.get("merge_sha"))
        r1.need(grant.positive(number) and r1.HEX40.fullmatch(tested or "")
                and r1.HEX40.fullmatch(merged or "") and result.get("ci_status") == "PASSED"
                and merged not in {control_sha, *(row[2] for row in history)},
                "HISTORY_MERGE_EVIDENCE")
        pr = get(gh.BASE + f"/pulls/{number}")
        r1.need(pr.get("number") == number and pr.get("merged") is True
                and pr.get("merge_commit_sha") == merged
                and pr.get("head", {}).get("sha") == tested,
                "HISTORY_MERGE_CHANGED")
        effect = r1.instant(pr["merged_at"])
        r1.need(previous_effect <= stamp <= effect < expires and effect <= now,
                "HISTORY_EFFECT_OUTSIDE_WINDOW")
        previous_effect = effect
        steps.append({**indexed, "evidence_state": "HISTORICAL_MERGE_CORROBORATED",
                      "pr_number": number, "tested_sha": tested, "merge_sha": merged})
        history.append((index, head, merged))
        head = merged
    # Non-atomic readback; disagreement is a HOLD, never a partial success.
    r1.need(index_view.observe(read_client, issue, pin, now=now) == snapshot
            and ordered.read_indexes(read_client, issue, pin, len(scope["steps"])) == indexes
            and historical_review(get, scope, issue, grant_run, control_sha, download)
                == (approved_at, review_digest), "HISTORY_EVIDENCE_CHANGED")
    return {**snapshot, "schema": "agentora.ordered-mission-history.v1",
            "observation": "HISTORICAL_PREFIX_CORROBORATED",
            "grant_run_id": grant_run, "control_sha": control_sha,
            "review_sha256": review_digest, "steps": steps,
            "corroborated_merges": len(history)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--scope-sha256", required=True)
    parser.add_argument("--grant-run", required=True, type=int)
    parser.add_argument("--control-sha", required=True)
    args = parser.parse_args(argv)
    try:
        token = os.environ["GITHUB_TOKEN"]
        result = reconstruct(hosted.GitHubAPI(token), gh.GitHub(token),
            issue=args.issue, pin=args.scope_sha256, grant_run=args.grant_run,
            control_sha=args.control_sha,
            download=lambda aid: bridge.artifacts.download_artifact(aid, token))
        print(json.dumps(result, sort_keys=True))
        return 0
    except (r1.Held, hosted.Held, bridge.artifacts.CloudReviewHeld,
            ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        print("ORDERED_HISTORY_HELD " + ordered.safe_reason(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
