"""Ordered mission linkage inside the existing R9/R10 SQLite ledger.

No new job queue, GitHub write, or execution authority. R10 still admits and
reconciles each R1 turn under its existing exact-owner-review policy.
Local MERGED records are continuity inputs, not transferable proof of authority.
"""
from datetime import datetime, timezone

import autonomous_mission_grant as grant
import autonomous_mission_scope as scope_contract
import autonomous_turn_contract as r1
import autonomous_turn_github as gh


class OrderedMissionLedger:
    def __init__(self, control, api, *, clock=None):
        self.control, self.api = control, api
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        with control.leases._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS r10_ordered_missions (
                scope_sha256 TEXT PRIMARY KEY, scope_json TEXT NOT NULL,
                mission_name TEXT NOT NULL UNIQUE,
                issue_number INTEGER NOT NULL UNIQUE, grant_run INTEGER NOT NULL UNIQUE,
                control_sha TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS r10_ordered_steps (
                scope_sha256 TEXT NOT NULL, step_index INTEGER NOT NULL,
                mission_id TEXT NOT NULL UNIQUE, task_sha256 TEXT NOT NULL UNIQUE,
                PRIMARY KEY (scope_sha256, step_index)
            )""")

    def _observe(self, row, now):
        return grant.verify_grant(self.api, issue_number=row["issue_number"],
            run_id=row["grant_run"], control_sha=row["control_sha"],
            expected_digest=row["scope_sha256"], now=now)

    def register(self, scope, *, issue_number, grant_run, control_sha):
        now = self.clock()
        scope_contract.validate_scope(scope, now)
        pin = scope_contract.scope_digest(scope)
        row = {"scope_sha256": pin, "issue_number": issue_number,
               "grant_run": grant_run, "control_sha": control_sha}
        self._observe(row, now)
        raw = r1.canonical(scope).decode()
        with self.control.leases._transaction() as db:
            existing = db.execute("""SELECT * FROM r10_ordered_missions
                WHERE scope_sha256=? OR mission_name=? OR issue_number=? OR grant_run=?""",
                (pin, scope["mission_id"], issue_number, grant_run)).fetchall()
            if existing:
                r1.need(len(existing) == 1 and existing[0]["scope_json"] == raw
                        and all(existing[0][key] == value for key, value in row.items()),
                        "ORDERED_MISSION_REPLAY_CONFLICT")
            else:
                db.execute("""INSERT INTO r10_ordered_missions
                    (scope_sha256,scope_json,mission_name,issue_number,grant_run,control_sha)
                    VALUES (?,?,?,?,?,?)""",
                    (pin, raw, scope["mission_id"], issue_number, grant_run, control_sha))
        return pin

    @staticmethod
    def _read(db, pin):
        mission = db.execute("SELECT * FROM r10_ordered_missions WHERE scope_sha256=?",
                             (pin,)).fetchone()
        r1.need(mission is not None, "ORDERED_MISSION_UNKNOWN")
        scope = r1.parse(mission["scope_json"])
        r1.need(scope_contract.scope_digest(scope) == pin, "ORDERED_SCOPE_CORRUPT")
        rows = db.execute("""SELECT s.step_index,s.mission_id,s.task_sha256,
                t.task_json,t.state,t.origin,t.run_id,t.pr_number,t.tested_sha,
                t.merge_sha,t.ci_status,m.state AS parent_state,m.source_sha,
                m.intake_digest,m.github_id,m.repository,m.kind
            FROM r10_ordered_steps s
            LEFT JOIN r10_r1_turns t ON t.mission_id=s.mission_id
            LEFT JOIN r9_missions m ON m.mission_id=s.mission_id
            WHERE s.scope_sha256=? ORDER BY s.step_index""", (pin,)).fetchall()
        return mission, scope, rows

    @staticmethod
    def _history(scope, rows):
        history = []
        head = scope["initial_source_sha"]
        r1.need(len(rows) <= len(scope["steps"]), "ORDERED_STEP_OVERFLOW")
        for i, row in enumerate(rows):
            r1.need(row["step_index"] == i and row["task_json"] is not None
                    and row["kind"] == "AGENTORA_R1_DOCS"
                    and row["github_id"] == r1.REPO_ID and row["repository"] == r1.REPO,
                    "ORDERED_STEP_LINK_INVALID")
            task = r1.parse(row["task_json"])
            step = scope["steps"][i]
            r1.need(row["task_sha256"] == row["intake_digest"] == r1.task_digest(task)
                    and row["source_sha"] == task["source_sha"] == head
                    and task["task_id"] == scope["mission_id"] + "-s" + str(i+1)
                    and task["phimada_request_sha256"] == scope_contract.scope_digest(scope)
                    and task["edits"] == [step["edit"]]
                    and task["allowed_paths"] == [step["edit"]["path"]]
                    and task["merge_policy"] == "docs" and task["max_repairs"] == 0,
                    "ORDERED_TASK_LINEAGE")
            if row["state"] != "MERGED":
                r1.need(i == len(rows)-1, "ORDERED_STEP_OUT_OF_SEQUENCE")
                return history, row["mission_id"]
            merged = row["merge_sha"]
            r1.need(row["parent_state"] == "R1_MERGED" and row["ci_status"] == "PASSED"
                    and grant.positive(row["run_id"]) and grant.positive(row["pr_number"])
                    and r1.HEX40.fullmatch(row["tested_sha"] or "")
                    and r1.HEX40.fullmatch(merged or "") and merged != head,
                    "ORDERED_MERGE_RECORD_INCOMPLETE")
            history.append((i, head, merged))
            head = merged
        return history, None

    def prepare_next(self, pin):
        """Read current grant, local continuity and actual source; no admission."""
        now = self.clock()
        with self.control.leases._connection() as db:
            mission, scope, rows = self._read(db, pin)
            history, pending = self._history(scope, rows)
        self._observe(mission, now)
        if pending:
            raise r1.Held("ORDERED_PREVIOUS_STEP_UNRESOLVED")
        head = gh.main_head(self.api)
        index = len(history)
        original = ""
        if index < len(scope["steps"]):
            path = scope["steps"][index]["edit"]["path"]
            original = gh.source_files(self.api, {"source_sha": head, "allowed_paths": [path]})[path]
        return scope_contract.compile_next(scope, pinned_digest=pin,
            current_head=head, verified_prior=history, original_text=original, now=now)

    def link_admitted(self, pin, mission_id):
        """Fence one already admitted, still unsubmitted R10 turn.

        Admission itself continues through TurnLane.enqueue and the RepoNerve
        event fence. A future controller will combine admission and linking.
        A crash before linkage can leave an unlinked R1 request, never a grant.
        """
        expected = self.prepare_next(pin)
        r1.need(expected is not None, "ORDERED_MISSION_COMPLETE")
        expected_digest = r1.task_digest(expected)
        with self.control.leases._transaction() as db:
            _, scope, rows = self._read(db, pin)
            history, pending = self._history(scope, rows)
            r1.need(pending is None and expected["task_id"] ==
                    scope["mission_id"] + "-s" + str(len(history)+1)
                    and expected["source_sha"] ==
                    (history[-1][2] if history else scope["initial_source_sha"]),
                    "ORDERED_CONCURRENT_ADVANCE")
            row = db.execute("""SELECT t.*,m.kind,m.state AS parent_state,
                    m.intake_digest,m.source_sha,m.github_id,m.repository
                FROM r10_r1_turns t JOIN r9_missions m USING(mission_id)
                WHERE t.mission_id=?""", (mission_id,)).fetchone()
            r1.need(row is not None and row["kind"] == "AGENTORA_R1_DOCS"
                    and row["github_id"] == r1.REPO_ID and row["repository"] == r1.REPO
                    and row["parent_state"] == "QUEUED" and row["state"] == "REQUESTED"
                    and row["origin"] is None and row["run_id"] is None
                    and row["pr_number"] is None
                    and row["intake_digest"] == expected_digest
                    and row["source_sha"] == expected["source_sha"]
                    and r1.canonical(r1.parse(row["task_json"])) == r1.canonical(expected),
                    "ORDERED_ADMISSION_MISMATCH")
            r1.need(db.execute("""SELECT 1 FROM r10_ordered_steps
                WHERE mission_id=? OR task_sha256=?""",
                (mission_id, expected_digest)).fetchone() is None, "ORDERED_STEP_ALREADY_LINKED")
            db.execute("""INSERT INTO r10_ordered_steps
                (scope_sha256,step_index,mission_id,task_sha256) VALUES (?,?,?,?)""",
                (pin,len(history),mission_id,expected_digest))
        return {"state": "LINKED_R1_REQUEST_ONLY", "step_index": len(history),
                "mission_id": mission_id, "task_sha256": expected_digest,
                "dispatch_authority": False, "merge_authority": False}

    def _verify_prior_merges(self, scope, rows, download):
        """Require fresh original R1 GitHub evidence, not just local MERGED."""
        import fleet_r10_r1 as bridge
        history = []
        for i, row in enumerate(rows):
            if row["state"] != "MERGED":
                break
            task = r1.parse(row["task_json"])
            # Reconstruct the full immutable task, including budgets and TTL,
            # at its original creation time, not from a claimed receipt.
            original = gh.source_files(self.api, task)[task["allowed_paths"][0]]
            expected = scope_contract.compile_next(scope,
                pinned_digest=scope_contract.scope_digest(scope),
                current_head=task["source_sha"], verified_prior=history,
                original_text=original, now=r1.instant(scope["created_utc"]))
            r1.need(r1.canonical(expected) == r1.canonical(task),
                    "ORDERED_PRIOR_TASK_MISMATCH")
            run_id = row["run_id"]
            run = self.api(f"{bridge.RUNS}/{run_id}")
            gh.run_identity(run, task, run_id, task["source_sha"])
            r1.need(run.get("event") == row["origin"]
                    and run.get("status") == "completed"
                    and run.get("conclusion") == "success", "ORDERED_PRIOR_RUN_NOT_SUCCESSFUL")
            jobs = bridge.job_records(self.api, run_id, task)
            r1.need(all(bridge.job_passed(jobs, name) for name in bridge.JOB_NAMES),
                    "ORDERED_PRIOR_JOBS_INCOMPLETE")
            approved = r1.instant(jobs["owner-authorization"].get("completed_at"))
            r1.need(r1.instant(task["created_utc"]) <= approved <
                    r1.instant(task["expires_utc"]), "ORDERED_PRIOR_APPROVAL_EXPIRED")
            gh.original_owner_review(self.api, task, run_id, task["source_sha"])
            bridge.frozen_plan(self.api, download, task, run_id)
            evidence, state, _ = bridge.independent_result(self.api, task, run_id, jobs)
            r1.need(state == "MERGED" and all(evidence.get(key) == row[key]
                    for key in ("pr_number", "tested_sha", "merge_sha", "ci_status")),
                    "ORDERED_PRIOR_MERGE_NOT_CORROBORATED")
            history.append((i, task["source_sha"], row["merge_sha"]))
        return history

    def advance_once(self, pin, observation, event_id, *, download):
        """Admit at most one next R1 request using the existing R9 transaction.

        A fresh, ingested RepoNerve event is required. This never dispatches,
        approves or merges a task; the existing R1 approval remains mandatory.
        A caller must invoke this method; there is no new background scheduler.
        """
        import fleet_r10_r1 as bridge
        import fleet_r9_mission_control as r9
        now = self.clock()
        with self.control.leases._connection() as db:
            mission, scope, rows = self._read(db, pin)
            history, pending = self._history(scope, rows)
        self._observe(mission, now)
        if pending:
            return {"state": "WAITING_FOR_EXISTING_R1", "mission_id": pending,
                    "dispatch_authority": False, "merge_authority": False}
        r1.need(self._verify_prior_merges(scope, rows, download) == history,
                "ORDERED_PRIOR_HISTORY_MISMATCH")
        head = gh.main_head(self.api)
        index = len(history)
        original = ""
        if index < len(scope["steps"]):
            path = scope["steps"][index]["edit"]["path"]
            original = gh.source_files(self.api, {"source_sha": head, "allowed_paths": [path]})[path]
        task = scope_contract.compile_next(scope, pinned_digest=pin,
            current_head=head, verified_prior=history, original_text=original, now=now)
        if task is None:
            return {"state": "ALL_ORDERED_R1_MERGES_CORROBORATED",
                    "dispatch_authority": False, "merge_authority": False,
                    "verified_complete": False}
        # Recheck source and grant immediately before entering the existing
        # local writer transaction. Remote revocation cannot be atomic with it.
        self._observe(mission, self.clock())
        r1.need(gh.main_head(self.api) == head, "MISSION_SOURCE_DRIFT")
        r1.validate(task, now=self.clock())
        task_sha = r1.task_digest(task)
        snapshot = [dict(row) for row in rows]

        def link(db, mission_id):
            current, _, current_rows = self._read(db, pin)
            r1.need(dict(current) == dict(mission)
                    and [dict(row) for row in current_rows] == snapshot,
                    "ORDERED_CONCURRENT_ADVANCE")
            db.execute("""INSERT INTO r10_ordered_steps
                (scope_sha256,step_index,mission_id,task_sha256) VALUES (?,?,?,?)""",
                (pin,index,mission_id,task_sha))

        result = self.control.enqueue_observed(observation, event_id,
            bridge.held_intake(task), confirmation=r9.CONFIRM,
            now=self.clock(), r1_task=task, _admission_hook=link)
        return {**result, "ordered_step_index": index,
                "task_sha256": task_sha, "dispatch_authority": False,
                "merge_authority": False}
