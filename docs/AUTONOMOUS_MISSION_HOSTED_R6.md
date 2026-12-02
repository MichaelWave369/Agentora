# No More GMED R6: hosted ordered mission transport

Part of #124. Reuses the existing scheduled Fleet R10 hosted docs workflow,
its concurrency group, GitHub issue comments and R1 independent verifier.
No local PC process, new database, new scheduler or new credential is needed
for this narrow hosted transport. It does not migrate all R9/RepoNerve state.

After normal infrastructure review and merge, obtain a genuine completed
protected mission grant (R2). Configure repository Actions variables:

- AGENTORA_ORDERED_MISSION_ISSUE: owner mission issue number.
- AGENTORA_ORDERED_MISSION_GRANT_RUN: original grant run ID.
- AGENTORA_ORDERED_MISSION_CONTROL_SHA: original grant workflow source SHA.
- AGENTORA_ORDERED_MISSION_SCOPE_SHA256: exact reviewed scope digest.
- AGENTORA_ORDERED_MISSION_ENABLED: leave unset for dry-run; true to permit
  bounded dispatch through the existing workflow.

When the issue variable is configured, the existing hosted workflow selects
only that ordered mission instead of its ordinary single-task scan. Dry-run
does not dispatch. A genuine bot fence for each exact scope and task is
written and read back before the existing R1 workflow dispatch. A lost
response or missing run link permanently holds that step: never delete the
fence to retry. Prior steps are reconstructed from immutable source and
verified using the existing R10 independent CI/merge and original owner
review verifier. A successful prior merge permits the next exact task.
Unrelated main changes, expired or revoked grants, ambiguous indexes, missing
evidence and incomplete comments hold. The operator should remove the issue
variable to restore the ordinary hosted scan.

The R6 baseline requires individual R1 protected owner reviews. R8 adds a separate opt-in standing-grant lane. R6 does not change
publisher or merge authority, permit model-written patches, or bypass branch
protection. GitHub comments are mutable by administrators; they are not an
immutable ledger, and remote revocation cannot atomically cancel a POST.
Do not run multiple controllers against the same mission or remove indexes.
The existing GitHub App and protected environment must be configured.
No live uninterrupted mission is claimed. Next: separately review an R1
standing-grant execution path, including fresh authorization at every effect.
Tests use synthetic GitHub responses only.
