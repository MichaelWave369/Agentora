# No More GMED R3: durable ordered mission linkage

Part of #124. OrderedMissionLedger attaches mission and step lineage to the
existing R9/R10 LeaseLedger SQLite database, not a new database or scheduler.
Registration re-reads the protected mission grant. A unique scope, issue and
grant run prevent conflicting reuse. Each step can link only an exact already
admitted R10 request, before submission, in one SQLite writer transaction.
No second dispatch fence is created: R10 retains its original fence.

After restart, prepare_next re-reads the grant and existing R10 states. An
unresolved/held step blocks progress. Only a locally reconciled R10 MERGED
record with complete source, PR, run, tested SHA and CI lineage can inform the
next exact source-bound task. The compiler independently checks current main
and original file bytes. This is local continuity, NOT fresh independent
GitHub merge attestation or standing dispatch permission.

The adapter deliberately does not admit, dispatch, merge or grant execution.
The existing R10 admission still needs a genuine RepoNerve event and individual
R1 owner review. Linking an already admitted request and admitting it are not
atomic together: an interruption may leave an unlinked R1 request. A future
controller must integrate both in the same R9 transaction, reverify actual
merge evidence, and check grant expiry/revocation at every privileged effect.
The local database is not a distributed hosted ledger. Hosted #124 remains open.

Run `python -m pytest -q server/tests/test_autonomous_mission_ledger.py`.
Tests exercise real SQLite restart/deduplication, synthetic merge lineage,
wrong tasks and grant failure. No actual mission or remote mutation is claimed.
