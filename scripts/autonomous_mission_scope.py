"""Ordered, exact-edit mission scope compiler for Autonomous R1.

This module has no GitHub access and grants NO execution or merge authority.
The existing R1 owner review is mandatory. A future trusted controller must
authenticate the scope digest, verify prior merges, fence consumption and check
revocation at effect time. Never pass worker assertions as verified history.
"""
from datetime import datetime, timedelta, timezone
import re

import autonomous_turn_contract as r1

SCHEMA = "agentora.autonomous-mission-scope.v1"
MAX_STEPS = 3
MAX_TTL = timedelta(hours=24)
ID = re.compile(r"[a-z][a-z0-9-]{5,55}\Z")


def scope_digest(scope):
    return r1.digest((SCHEMA + "\n").encode() + r1.canonical(scope))


def validate_scope(scope, now):
    r1.need(isinstance(scope, dict) and set(scope) == {
        "schema", "mission_id", "repository", "repository_id",
        "initial_source_sha", "created_utc", "expires_utc", "steps"
    }, "MISSION_FIELDS")
    r1.need(scope["schema"] == SCHEMA and scope["repository"] == r1.REPO
            and type(scope["repository_id"]) is int
            and scope["repository_id"] == r1.REPO_ID, "MISSION_REPOSITORY")
    r1.need(isinstance(scope["mission_id"], str)
            and ID.fullmatch(scope["mission_id"]), "MISSION_ID")
    r1.need(isinstance(scope["initial_source_sha"], str)
            and r1.HEX40.fullmatch(scope["initial_source_sha"]), "MISSION_SOURCE")
    created, expires = r1.instant(scope["created_utc"]), r1.instant(scope["expires_utc"])
    r1.need(created <= now < expires and timedelta(0) < expires-created <= MAX_TTL,
            "MISSION_EXPIRED")
    steps = scope["steps"]
    r1.need(isinstance(steps, list) and 1 <= len(steps) <= MAX_STEPS,
            "MISSION_STEP_COUNT")
    seen = set()
    for step in steps:
        r1.need(isinstance(step, dict) and set(step) == {
            "edit", "max_changed_lines", "max_patch_bytes"
        }, "MISSION_STEP_FIELDS")
        edit = step["edit"]
        r1.need(isinstance(edit, dict), "MISSION_EDIT")
        path = edit.get("path")
        # Limit the first lane to existing Markdown beneath docs/, not README,
        # workflows, configuration, source, symlinks or arbitrary commands.
        r1.need(r1.safe_path(path) and path.startswith("docs/")
                and path.endswith(".md") and r1.is_doc(path), "MISSION_PATH")
        r1.edits_valid([edit], [path])
        r1.need(path not in seen, "MISSION_REPEAT_PATH")
        seen.add(path)
        r1.need(type(step["max_changed_lines"]) is int
                and 1 <= step["max_changed_lines"] <= 20
                and type(step["max_patch_bytes"]) is int
                and 64 <= step["max_patch_bytes"] <= 4000, "MISSION_BUDGET")
    return scope


def compile_next(scope, *, pinned_digest, current_head, verified_prior,
                 original_text, now=None):
    """Compile the next R1 task from externally verified merge history.

    verified_prior is trusted-controller input, NOT a receipt parser or an
    authorization source. Each tuple is (step_index, source_sha, merge_sha).
    Callers must independently verify task identity and real merge evidence.
    No persistence or atomic claim occurs here; duplicate calls produce the
    same task for the same inputs and must be fenced by the existing queue.
    """
    now = now or datetime.now(timezone.utc)
    validate_scope(scope, now)
    r1.need(isinstance(pinned_digest, str)
            and pinned_digest == scope_digest(scope), "MISSION_DIGEST_MISMATCH")
    r1.need(isinstance(verified_prior, (list, tuple))
            and len(verified_prior) <= len(scope["steps"]), "MISSION_HISTORY")
    head = scope["initial_source_sha"]
    seen = {head}
    for i, item in enumerate(verified_prior):
        r1.need(isinstance(item, (list, tuple)) and len(item) == 3,
                "MISSION_HISTORY")
        index, source, merged = item
        r1.need(type(index) is int and index == i and source == head
                and isinstance(merged, str) and r1.HEX40.fullmatch(merged)
                and merged not in seen, "MISSION_HISTORY_CHAIN")
        head = merged
        seen.add(head)
    r1.need(current_head == head, "MISSION_SOURCE_DRIFT")
    index = len(verified_prior)
    if index == len(scope["steps"]):
        return None
    step = scope["steps"][index]
    edit = step["edit"]
    path = edit["path"]
    # Stable timestamps are bounded by the original scope, not silently renewed.
    task = {
        "schema": r1.SCHEMA,
        "task_id": scope["mission_id"] + "-s" + str(index+1),
        "repository": r1.REPO, "repository_id": r1.REPO_ID,
        "target_branch": "main", "source_sha": head,
        "created_utc": scope["created_utc"], "expires_utc": scope["expires_utc"],
        "acceptance": ["Apply only the exact frozen documentation edit."],
        "allowed_paths": [path], "max_files": 1,
        "max_changed_lines": step["max_changed_lines"],
        "max_patch_bytes": step["max_patch_bytes"], "tests": ["docs-contract"],
        "max_repairs": 0, "merge_policy": "docs", "edits": [dict(edit)],
        "repairs": [], "human_scope": "Exact ordered mission edit; R1 owner approval still required.",
        "phimada_request_sha256": pinned_digest,
    }
    r1.validate(task, now)
    r1.proposal(task, {path: original_text}, 0)
    return task
