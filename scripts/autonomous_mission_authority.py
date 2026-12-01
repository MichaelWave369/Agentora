"""Read-only standing-grant evidence verifier for an exact hosted R1 task.

No execution or merge authority is returned. R1 individual owner approval
remains mandatory. This is the independently testable proof component for a
future separately reviewed standing-grant execution lane.
"""
from datetime import datetime, timezone
import io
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
                "grant_proof":proof,"dispatch_authority":False,"merge_authority":False}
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
