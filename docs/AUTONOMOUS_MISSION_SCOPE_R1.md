# Φ Operation No More GMED — ordered mission scope

Part of [canonical mission #124](https://github.com/MichaelWave369/Agentora/issues/124).
This first executable policy component compiles a frozen sequence of up to three
exact documentation edits into the existing Autonomous R1 task format.
No new queue, credential, GitHub workflow or approval path is created.

The mission fixes the repository, initial main SHA, expiry (at most 24 hours),
unique docs Markdown paths, complete original-file digests, literal old/new
bytes and per-step diff budgets. It cannot choose code paths, tests, commands,
repair rules or permissions. Each next task uses the preceding independently
verified merge SHA; unrelated main drift holds. The original expiry is never
extended. Stable task IDs permit the existing queue to fence duplicate claims.

The compiler is NOT an authorization verifier. Its pinned digest and preceding
merge chain must come from a trusted future controller, not issue text,
model output or imported receipts. It does not authenticate an owner, validate
a real GitHub merge, inspect tree modes, claim an atomic queue lease, check
revocation or dispatch anything. R1 retains all existing exact owner reviews,
publisher checks, protections and independent merge gates.

Next: connect the existing R9/R10 ledger to independently authenticated
mission approval and durable step consumption, use the existing R1 evidence
verifier to supply merge history, and integrate a private PhiMada control
surface. Require live revocation/expiry checks at every privileged effect,
atomic replay fencing and adversarial tests before enabling any standing
authorization. No existing GitHub environment gate is removed by this PR.

Run:
`python -m pytest -q server/tests/test_autonomous_mission_scope.py`

Passing synthetic policy tests does not establish a real hosted mission.
