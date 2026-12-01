# No More GMED R4: ordered advancement into R9

Part of #124. The existing ordered ledger now exposes advance_once(pin,
observation, event_id, download=...). It observes the registered grant, waits
if a step is unresolved, and verifies every previous R1 merge using the existing
R10 independent verifier, original protected review, job records and original
digest-checked plan ZIP. It reconstructs the exact ordered task and checks
current main and original file bytes before admission.

The existing R9 enqueue_observed path takes a trusted internal transaction
hook to insert the ordered step in the SAME SQLite transaction as the mission,
R1 request and RepoNerve event fence. Failed linkage rolls back admission;
replayed events cannot create new linkage. No second queue is introduced.
Each new admission requires an eligible current ingested RepoNerve event.
The method is callable, not automatically scheduled; no new GitHub workflow
or dispatch authority is enabled. Existing R1 exact task reviews remain
required. Closing the mission issue prevents subsequent admissions when
observed; local SQLite cannot atomically revoke a remote GitHub mutation.
The existing R10 submission path is unchanged and individual R1 approval
remains mandatory even for already admitted tasks.

Tests cover real SQLite atomic admission/rollback and restart, plus synthetic
refusal of uncorroborated history. They do not establish live GitHub
qualification or successful autonomous execution. Next: wire a bounded
controller to the existing watcher, add live grant checks at dispatch and
publisher/merge effects, then connect PhiMada's private operator controls.
Hosted persistence remains outstanding; #124 is still open.
