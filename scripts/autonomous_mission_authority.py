"""Read-only standing-grant evidence verifier for an exact hosted R1 task.

No execution or merge authority is returned. R1 individual owner approval
remains mandatory. This is the independently testable proof component for a
future separately reviewed standing-grant execution lane.
"""
from datetime import datetime, timezone
import io
import os
import time
import zipfile

import autonomous_mission_grant as grant
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import autonomous_turn_github as gh
import fleet_r10_r1 as bridge

GRANT_JOBS = {"plan","owner-authorization"}


def grant_provenance(api, scope, run_id, control_sha, *, download):
    """Check original completed first-attempt grant jobs and frozen scope ZIP.

    Caller must additionally read the live grant/revocation handle. This
    function does not authenticate approval alone.
    """
    grant.check_run(api,scope,run_id,control_sha,completed=True)
    result = api(f"{bridge.RUNS}/{run_id}/jobs?per_page=20")
    rows = result.get("jobs")
    r1.need(isinstance(rows,list) and len(rows) == result.get("total_count") == 2,
            "MISSION_GRANT_JOB_LIST_INCOMPLETE")
    jobs = {}
    for job in rows:
        name = job.get("name")
        r1.need(name in GRANT_JOBS and name not in jobs and
                job.get("run_id") == run_id and job.get("run_attempt") == 1 and
                job.get("head_sha") == control_sha and grant.positive(job.get("id"))
                and job.get("status") == "completed" and job.get("conclusion") == "success",
                "MISSION_GRANT_JOB_IDENTITY")
        jobs[name] = job
    plan_time = r1.instant(jobs["plan"].get("completed_at"))
    approval_time = r1.instant(jobs["owner-authorization"].get("completed_at"))
    r1.need(r1.instant(scope["created_utc"]) <= plan_time <= approval_time <
            r1.instant(scope["expires_utc"]), "MISSION_GRANT_JOB_WINDOW")
    catalog = api(f"{bridge.RUNS}/{run_id}/artifacts?per_page=20")
    artifacts = catalog.get("artifacts")
    r1.need(isinstance(artifacts,list) and len(artifacts) == catalog.get("total_count") < 20,
            "MISSION_GRANT_ARTIFACT_LIST_INCOMPLETE")
    matches = [a for a in artifacts if a.get("name") == f"mission-scope-{run_id}"]
    r1.need(len(matches) == 1, "MISSION_GRANT_SCOPE_ARTIFACT_REQUIRED")
    item = matches[0]
    size = item.get("size_in_bytes")
    pin = item.get("digest","")
    r1.need(grant.positive(item.get("id")) and grant.positive(size)
            and size <= bridge.MAX_ARCHIVE and item.get("expired") is False
            and isinstance(pin,str) and pin.startswith("sha256:")
            and r1.HEX64.fullmatch(pin[7:]), "MISSION_GRANT_SCOPE_ARTIFACT_METADATA")
    origin = item.get("workflow_run")
    if origin is not None:
        r1.need(origin.get("id") == run_id and origin.get("repository_id") == r1.REPO_ID
                and origin.get("head_sha") == control_sha, "MISSION_GRANT_ARTIFACT_ORIGIN")
    raw = download(item["id"])
    r1.need(isinstance(raw,bytes) and len(raw) == size
            and "sha256:"+r1.digest(raw) == pin,"MISSION_GRANT_ARTIFACT_DIGEST")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            r1.need(len(members) == 1 and members[0].filename == "mission-scope.json"
                and 0 < members[0].file_size <= r1.MAX_JSON,
                "MISSION_GRANT_SCOPE_ZIP_ENTRY")
            frozen = r1.parse(archive.read(members[0]))
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise r1.Held("MISSION_GRANT_SCOPE_ZIP_INVALID") from None
    r1.need(r1.canonical(frozen) == r1.canonical(scope),
            "MISSION_GRANT_FROZEN_SCOPE_MISMATCH")
    return {"grant_run":run_id,"scope_sha256":scope_contract.scope_digest(scope),
            "artifact_id":item["id"],"artifact_sha256":pin,
            "owner_job_id":jobs["owner-authorization"]["id"]}


def verify_active_task(client, api, task, active_run, *, issue, grant_run,
                       control_sha, pin, download, clock=None, verify_prior=None):
    """Independently reconstruct the active hosted task and its full lineage.

    Call only after the hosted run link and original R1 plan artifact exist.
    Does not accept a task receipt, model statement or prior local MERGED flag
    as evidence. The result cannot be used as an authorization token.
    """
    # Lazy imports avoid a circular dependency with the hosted transport.
    import fleet_r10_hosted_ordered as hosted
    import fleet_r10_hosted_reconcile as reconcile
    verify_prior = verify_prior or reconcile.verified_result
    clock = clock or (lambda: datetime.now(timezone.utc))

    def live_grant():
        result = grant.verify_grant(api,issue_number=issue,run_id=grant_run,
            control_sha=control_sha,expected_digest=pin,now=clock())
        scope = grant.read_scope(api,issue,clock())
        r1.need(scope_contract.scope_digest(scope) == pin,"GRANT_SCOPE_CHANGED")
        return scope,result

    scope,review = live_grant()
    proof = grant_provenance(api,scope,grant_run,control_sha,download=download)
    r1.validate(task,now=clock())
    r1.need(grant.positive(active_run) and active_run != grant_run,
            "MISSION_ACTIVE_RUN_INVALID")
    indexes = hosted.read_indexes(client,issue,pin,len(scope["steps"]))
    head = scope["initial_source_sha"]
    history,seen_runs = [],{grant_run}
    for index,step in enumerate(scope["steps"]):
        path = step["edit"]["path"]
        source = gh.source_files(api,{"source_sha":head,"allowed_paths":[path]})[path]
        expected = scope_contract.compile_next(scope,pinned_digest=pin,
            current_head=head,verified_prior=history,original_text=source,now=clock())
        digest = r1.task_digest(expected)
        fence = indexes.get((index,"fence"))
        link = indexes.get((index,"run"))
        r1.need(fence == (digest,None) and link is not None and link[0] == digest
                and link[1] not in seen_runs,"MISSION_ACTIVE_INDEX_INVALID")
        rid = link[1]
        seen_runs.add(rid)
        if rid == active_run:
            r1.need(not any(i > index for i,_ in indexes),
                    "MISSION_ACTIVE_NOT_LAST_STEP")
            r1.need(r1.canonical(task) == r1.canonical(expected),
                    "MISSION_ACTIVE_TASK_MISMATCH")
            run = api(f"{bridge.RUNS}/{rid}")
            gh.run_identity(run,expected,rid,head)
            r1.need(run.get("event") == "workflow_dispatch"
                and all(run.get(k,{}).get("id") == hosted.hosted.BOT_ID
                        and run.get(k,{}).get("type") == "Bot"
                        and run.get(k,{}).get("login") == "github-actions[bot]"
                        for k in ("actor","triggering_actor"))
                and run.get("status") in ("in_progress","waiting","pending","queued"),
                "MISSION_ACTIVE_RUN_NOT_HOSTED")
            jobs = bridge.job_records(api,rid,expected)
            r1.need(bridge.job_passed(jobs,"plan"),"MISSION_ACTIVE_PLAN_REQUIRED")
            bridge.frozen_plan(api,download,expected,rid)
            r1.need(gh.main_head(api) == head,"MISSION_SOURCE_DRIFT")
            _,latest = live_grant()
            r1.need(latest == review and hosted.read_indexes(client,issue,pin,len(scope["steps"])) == indexes,
                    "MISSION_ACTIVE_EVIDENCE_CHANGED")
            r1.validate(expected,now=clock())
            return {"state":"STANDING_TASK_EVIDENCE_CORROBORATED_NOT_AUTHORIZED",
                "issue":issue,"grant_run":grant_run,"run_id":rid,"step_index":index,
                "task_sha256":digest,"scope_sha256":pin,"source_sha":head,
                "grant_proof":proof,"review_sha256":review.get("review_sha256"),
                "dispatch_authority":False,"merge_authority":False}
        result = verify_prior(client,expected,rid)
        r1.need(isinstance(result,dict) and result.get("ci_status") == "PASSED"
                and grant.positive(result.get("pr_number"))
                and isinstance(result.get("merge_sha"),str)
                and r1.HEX40.fullmatch(result["merge_sha"]),
                "MISSION_PRIOR_MERGE_REQUIRED")
        merged = result["merge_sha"]
        r1.need(merged not in {scope["initial_source_sha"],*(x[2] for x in history)},
                "MISSION_PRIOR_MERGE_CHAIN")
        history.append((index,head,merged))
        head = merged
    raise r1.Held("MISSION_ACTIVE_RUN_NOT_LINKED")


def _hosted_run(run):
    return run.get("event") == "workflow_dispatch" and all(
        run.get(k,{}).get("id") == 41898282
        and run.get(k,{}).get("type") == "Bot"
        and run.get(k,{}).get("login") == "github-actions[bot]"
        for k in ("actor","triggering_actor"))


def ordered_completed_result(client, task, run_id, *, api, pin, download):
    """Read back a completed exact task in an already verified ordered chain.

    Caller MUST reconstruct the task and verify the original mission grant.
    Never use this to authorize a new task, or in the generic R1 reconciler.
    """
    gh.identity(api)
    r1.need(task["phimada_request_sha256"] == pin and task["merge_policy"] == "docs"
            and task["max_repairs"] == 0, "STANDING_PRIOR_SCOPE")
    run = api(f"{bridge.RUNS}/{run_id}")
    gh.run_identity(run,task,run_id,task["source_sha"])
    r1.need(_hosted_run(run),"STANDING_PRIOR_NOT_HOSTED")
    if run.get("status") != "completed":
        return None
    r1.need(run.get("conclusion") == "success","STANDING_PRIOR_RUN_FAILED")
    jobs = bridge.job_records(api,run_id,task)
    r1.need(all(bridge.job_passed(jobs,name)
                for name in bridge.JOB_NAMES-{"owner-authorization"}),
            "STANDING_PRIOR_JOBS_NOT_GREEN")
    owner_job = jobs.get("owner-authorization",{})
    standing_job = jobs.get("standing-authorization",{})
    if bridge.job_passed(jobs,"standing-authorization"):
        r1.need(owner_job.get("status") == "completed"
                and owner_job.get("conclusion") == "skipped","STANDING_PRIOR_MODE_AMBIGUOUS")
        approved = standing_job
    else:
        r1.need(bridge.job_passed(jobs,"owner-authorization")
                and (not standing_job or (standing_job.get("status") == "completed"
                    and standing_job.get("conclusion") == "skipped")),
                "STANDING_PRIOR_APPROVAL_REQUIRED")
        gh.original_owner_review(api,task,run_id,task["source_sha"])
        approved = owner_job
    stamp = r1.instant(approved.get("completed_at"))
    r1.need(r1.instant(task["created_utc"]) <= stamp < r1.instant(task["expires_utc"]),
            "STANDING_PRIOR_APPROVAL_WINDOW")
    bridge.frozen_plan(api,download,task,run_id)
    result,state,reason = bridge.independent_result(api,task,run_id,jobs)
    r1.need(state == "MERGED" and reason is None and result.get("ci_status") == "PASSED",
            "STANDING_PRIOR_MERGE_NOT_VERIFIED")
    return result


def stage_authority(_write_api,task,run_id,control_sha):
    """Trusted workflow adapter. No fallback to ordinary owner review.

    Workflow vars are configuration, not proof. All grant, task, run and
    prior-merge evidence is re-read on every call using a separate read token.
    """
    import fleet_r10_hosted_dispatch as transport
    import fleet_r10_hosted_ordered as hosted
    r1.need(os.getenv("STANDING_MODE") == "true"
            and os.getenv("ORDERED_STANDING_ENABLED") == "true"
            and os.getenv("ORDERED_ENABLED") == "true","STANDING_EXECUTION_DISABLED")
    r1.validate(task)
    r1.need(task["merge_policy"] == "docs" and task["max_repairs"] == 0
            and task["source_sha"] == control_sha, "STANDING_EXECUTION_SCOPE")
    try:
        issue = int(os.environ["ORDERED_ISSUE"])
        grant_run = int(os.environ["ORDERED_GRANT_RUN"])
        original_sha = os.environ["ORDERED_CONTROL_SHA"]
        pin = os.environ["ORDERED_SCOPE_SHA256"]
        token = os.environ["STANDING_READ_TOKEN"]
    except (ValueError,KeyError):
        raise r1.Held("STANDING_CONFIGURATION_INVALID") from None
    r1.need(grant.positive(issue) and grant.positive(grant_run)
            and r1.HEX40.fullmatch(original_sha) and r1.HEX64.fullmatch(pin)
            and task["phimada_request_sha256"] == pin and bool(token),
            "STANDING_CONFIGURATION_SCOPE_MISMATCH")
    api,client = gh.GitHub(token),transport.GitHubAPI(token)
    download = lambda aid: bridge.artifacts.download_artifact(aid,token)
    # A successful dispatch may start before its response link is recorded.
    # Wait only for the exact link, bounded, with no POST or retry of dispatch.
    for attempt in range(7):
        indexes = hosted.read_indexes(client,issue,pin,scope_contract.MAX_STEPS)
        if any(k[1] == "run" and v == (r1.task_digest(task),run_id)
               for k,v in indexes.items()):
            break
        if attempt == 6:
            raise r1.Held("STANDING_ORIGINAL_RUN_LINK_UNAVAILABLE")
        time.sleep(5)
    try:
        evidence = verify_active_task(client,api,task,run_id,issue=issue,
            grant_run=grant_run,control_sha=original_sha,pin=pin,download=download,
            verify_prior=lambda c,t,r: ordered_completed_result(c,t,r,api=api,
                pin=pin,download=download))
    except (transport.Held,bridge.artifacts.CloudReviewHeld) as exc:
        raise r1.Held("STANDING_EVIDENCE_UNAVAILABLE") from None
    r1.need(evidence.get("state") == "STANDING_TASK_EVIDENCE_CORROBORATED_NOT_AUTHORIZED"
            and r1.HEX64.fullmatch(evidence.get("review_sha256") or ""),
            "STANDING_EVIDENCE_INCOMPLETE")
    return {"authorization_kind":"protected_mission_grant_v1",
            "owner_id":r1.OWNER_ID,"run_id":run_id,"control_sha":control_sha,
            "task_sha256":r1.task_digest(task),"github_review_sha256":evidence["review_sha256"],
            "mission_issue":issue,"mission_grant_run":grant_run,
            "mission_scope_sha256":pin,"mission_step_index":evidence["step_index"],
            "mission_grant_control_sha":original_sha}
