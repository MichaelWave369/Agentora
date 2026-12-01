# No More GMED R7: independently verified standing-grant evidence

Part of #124. The hosted controller now requires original grant plan and owner
authorization job records, both green and within the scope lifetime, and the
digest-checked original frozen mission-scope ZIP. It continues to re-read the
live protected grant, current source and issue revocation handle.

The new verify_active_task function reconstructs every prior ordered task,
requires real prior merge evidence using the existing R10 verifier, binds the
current task to the original bot fence and exact run link, reads the real
first-attempt hosted R1 run, and checks its frozen plan artifact and current
main. A second live grant/index read checks for drift. This is a read-only
evidence component, not a transferable grant or a new authorization policy.

The existing R1 protected owner review, publisher and merge gate remain
unchanged. The verifier must be integrated into each trusted privileged stage
in a separately reviewed opt-in execution path before one approval can
actually cover multiple turns. The current task run link may arrive after the
plan job starts; do not weaken verification or retry dispatch to resolve it.
Missing or expired artifacts, API visibility, grant changes or ambiguous
indexes cause holds. GitHub comments are not immutable storage and revocation
cannot atomically stop a concurrent remote mutation.

Tests exercise synthetic GitHub job and ZIP evidence and exact task lineage.
No hosted grant or uninterrupted mission has been field-qualified.
