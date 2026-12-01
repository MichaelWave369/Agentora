"""Bounded hosted ordered mission transport using existing R10/R1 evidence.

No owner-approval bypass, publisher credential, or new workflow/scheduler.
The existing hosted workflow serializes writes; bot comments fence each
submission before POST. A lost response holds permanently, never retries.
"""
from datetime import datetime, timezone
import json
import os
import re
import sys

import autonomous_mission_grant as grant
import autonomous_mission_authority as authority
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import autonomous_turn_github as gh
import fleet_r10_hosted_dispatch as hosted
import fleet_r10_hosted_reconcile as reconcile
import fleet_r10_r1 as bridge

PREFIX = "<!-- agentora-r10-ordered-v1 "


def marker(kind, issue, pin, index, task_sha):
    return f"{PREFIX}{kind} issue={issue} scope={pin} step={index} task={task_sha} -->"


def read_indexes(client, issue, pin, steps):
    """Read only genuine bot comments; reject ambiguous or foreign indexes."""
    indexes = {}
    pattern = re.compile(re.escape(PREFIX) +
        r"(fence|run) issue=([1-9][0-9]*) scope=([0-9a-f]{64}) "
        r"step=([0-9]+) task=([0-9a-f]{64}) -->(?:\nrun=([1-9][0-9]*))?\Z")
    for row in reconcile.comments(client, issue):
        if not reconcile._bot(row) or not row["body"].startswith(PREFIX):
            continue
        matched = pattern.fullmatch(row["body"])
        r1.need(matched is not None, "ORDERED_HOSTED_INDEX_MALFORMED")
        kind, number, digest, step, task_sha, run_id = matched.groups()
        r1.need(number == str(issue) and digest == pin and len(step) == 1
                and int(step) < steps, "ORDERED_HOSTED_INDEX_SCOPE")
        i = int(step)
        key = (i, kind)
        r1.need(key not in indexes and ((kind == "run") == (run_id is not None)),
                "ORDERED_HOSTED_INDEX_DUPLICATE")
        if run_id is not None:
            r1.need(len(run_id) <= 16 and bridge.positive(int(run_id)),
                    "ORDERED_HOSTED_RUN_ID_INVALID")
        indexes[key] = (task_sha, int(run_id) if run_id else None)
    return indexes


def advance(client, api, *, issue, run_id, control_sha, pin, enabled=False,
            clock=None, verify=None, standing=False, trace=None, diagnose=False):
    trace = trace or (lambda _: None)
    if diagnose:
        r1.need(not enabled, "ORDERED_DIAGNOSTIC_MUST_BE_READ_ONLY")
    clock = clock or (lambda: datetime.now(timezone.utc))

    def recheck():
        grant.verify_grant(api, issue_number=issue, run_id=run_id,
            control_sha=control_sha, expected_digest=pin, now=clock())
        scope = grant.read_scope(api, issue, clock())
        r1.need(scope_contract.scope_digest(scope) == pin, "GRANT_SCOPE_CHANGED")
        return scope

    trace("LIVE_GRANT")
    scope = recheck()
    trace("GRANT_JOB_AND_ARTIFACT_PROVENANCE")
    authority.grant_provenance(api,scope,run_id,control_sha,
        download=lambda aid: bridge.artifacts.download_artifact(aid,client.token))
    trace("ISSUE_INDEX")
    indexes = read_indexes(client, issue, pin, len(scope["steps"]))
    if verify is None:
        verify = lambda c,t,r: authority.ordered_completed_result(c,t,r,api=api,pin=pin,
            download=lambda aid: bridge.artifacts.download_artifact(aid,client.token))
    history = []
    head = scope["initial_source_sha"]
    seen_runs = set()
    for index, step in enumerate(scope["steps"]):
        trace("STEP_SOURCE_READ")
        path = step["edit"]["path"]
        source = gh.source_files(api, {"source_sha":head,"allowed_paths":[path]})[path]
        trace("STEP_COMPILE")
        task = scope_contract.compile_next(scope, pinned_digest=pin,
            current_head=head, verified_prior=history, original_text=source, now=clock())
        task_sha = r1.task_digest(task)
        fence, link = indexes.get((index,"fence")), indexes.get((index,"run"))
        later = any(i > index for i, _ in indexes)
        if not fence:
            r1.need(link is None and not later, "ORDERED_HOSTED_INDEX_GAP")
            trace("MAIN_SOURCE")
            r1.need(gh.main_head(api) == head, "MISSION_SOURCE_DRIFT")
            if diagnose:
                trace("OWNER_ENVIRONMENT")
                gh.owner_environment(api)
                trace("RULESET_READ")
                gh.rules(api)
                trace("FINAL_GRANT_READ")
                recheck()
                trace("DIAGNOSTIC_COMPLETE")
                return {"state":"READ_ONLY_DIAGNOSTIC_PASSED","step":index,
                        "task_sha256":task_sha,"dispatch_authority":False}
            if not enabled:
                return {"state":"ELIGIBLE_NOT_DISPATCHED","step":index,"task_sha256":task_sha}
            gh.owner_environment(api)
            gh.rules(api)
            recheck()
            r1.validate(task,now=clock())
            r1.need(gh.main_head(api) == head, "MISSION_SOURCE_DRIFT")
            r1.need(read_indexes(client,issue,pin,len(scope["steps"])) == indexes,
                    "ORDERED_HOSTED_INDEX_CHANGED")
            body = marker("fence",issue,pin,index,task_sha)
            confirmed = client.request(f"/issues/{issue}/comments",payload={"body":body})
            r1.need(isinstance(confirmed,dict) and bridge.positive(confirmed.get("id")),
                    "ORDERED_HOSTED_FENCE_UNCONFIRMED")
            # Confirm the durable fence and re-read grant before irreversible POST.
            expected = {**indexes,(index,"fence"):(task_sha,None)}
            r1.need(read_indexes(client,issue,pin,len(scope["steps"])) == expected,
                    "ORDERED_HOSTED_FENCE_READBACK")
            recheck()
            r1.validate(task,now=clock())
            r1.need(gh.main_head(api) == head, "MISSION_SOURCE_DRIFT")
            inputs = {"task_json":r1.canonical(task).decode()}
            if standing:
                inputs["standing_mission"] = "true"
            response = client.request(hosted.DISPATCH,payload={
                "ref":"main","return_run_details":True,"inputs":inputs})
            rid = response.get("workflow_run_id")
            r1.need(bridge.positive(rid) and rid not in seen_runs and
                response.get("html_url") == f"{bridge.REPO_URL}/actions/runs/{rid}" and
                response.get("run_url") == f"{hosted.API_ROOT}/actions/runs/{rid}",
                "ORDERED_HOSTED_SUBMISSION_UNCERTAIN")
            body = marker("run",issue,pin,index,task_sha)+f"\nrun={rid}"
            confirmed = client.request(f"/issues/{issue}/comments",payload={"body":body})
            r1.need(isinstance(confirmed,dict) and bridge.positive(confirmed.get("id")),
                    "ORDERED_HOSTED_RUN_LINK_UNCONFIRMED")
            return {"state":("DISPATCHED_STANDING_GRANT" if standing else
                "DISPATCHED_AWAITING_R1_OWNER_REVIEW"),"step":index,"run_id":rid}
        r1.need(fence == (task_sha,None), "ORDERED_HOSTED_TASK_DIGEST")
        if link is None:
            r1.need(not later,"ORDERED_HOSTED_INDEX_GAP")
            return {"state":"HELD_SUBMISSION_UNCERTAIN","step":index}
        r1.need(link[0] == task_sha and link[1] not in seen_runs,
                "ORDERED_HOSTED_RUN_LINK_INVALID")
        seen_runs.add(link[1])
        evidence = verify(client,task,link[1])
        if evidence is None:
            r1.need(not later,"ORDERED_HOSTED_INDEX_GAP")
            return {"state":"AWAITING_R1_COMPLETION","step":index,"run_id":link[1]}
        merged = evidence.get("merge_sha")
        r1.need(isinstance(merged,str) and r1.HEX40.fullmatch(merged)
                and merged not in {scope["initial_source_sha"],*(x[2] for x in history)}
                and evidence.get("ci_status") == "PASSED"
                and bridge.positive(evidence.get("pr_number")), "ORDERED_HOSTED_MERGE_EVIDENCE")
        history.append((index,head,merged))
        head = merged
    recheck()
    r1.need(gh.main_head(api) == head,"MISSION_SOURCE_DRIFT")
    return {"state":"ALL_ORDERED_R1_MERGES_CORROBORATED","steps":len(history),
            "verified_complete":False}


def safe_reason(exc):
    # Fixed diagnostic codes are generated inside our trusted verifiers.
    # Never print arbitrary exceptions, signed URLs, raw API bodies or tokens.
    if isinstance(exc,(r1.Held,hosted.Held,bridge.artifacts.CloudReviewHeld)):
        code = str(exc)
        if re.fullmatch(r"[A-Z][A-Z0-9_]{1,99}",code):
            return code
        return "HELD_UNCLASSIFIED"
    return {
        ValueError:"INPUT_VALUE_INVALID",
        TypeError:"INPUT_TYPE_INVALID",
        KeyError:"INPUT_KEY_MISSING",
        AttributeError:"INPUT_ATTRIBUTE_MISSING",
        OSError:"IO_UNAVAILABLE",
    }.get(type(exc),"INPUT_OR_API_UNAVAILABLE")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([],["--diagnose"]):
        print("ORDERED_HOSTED_HELD INVALID_ARGUMENTS",file=sys.stderr)
        return 3
    diagnose = argv == ["--diagnose"]
    phase = "CONFIGURATION"

    def trace(value):
        nonlocal phase
        phase = value
        print("ORDERED_HOSTED_PHASE "+value,flush=True)

    try:
        token = os.environ["GITHUB_TOKEN"]
        result = advance(hosted.GitHubAPI(token),gh.GitHub(token),
            issue=int(os.environ["ORDERED_ISSUE"]),
            run_id=int(os.environ["ORDERED_GRANT_RUN"]),
            control_sha=os.environ["ORDERED_CONTROL_SHA"],
            pin=os.environ["ORDERED_SCOPE_SHA256"],
            enabled=not diagnose and os.getenv("ORDERED_ENABLED") == "true",
            standing=not diagnose and os.getenv("ORDERED_STANDING_ENABLED") == "true",
            trace=trace,diagnose=diagnose)
        print(json.dumps(result,sort_keys=True))
        return 3 if result["state"].startswith("HELD") else 0
    except (r1.Held, hosted.Held, bridge.artifacts.CloudReviewHeld,
            ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
        print("ORDERED_HOSTED_HELD phase="+phase+" reason="+safe_reason(exc),file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
