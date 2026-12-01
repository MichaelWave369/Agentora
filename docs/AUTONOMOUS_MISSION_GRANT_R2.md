# No More GMED R2: protected mission review

Part of #124. The existing exact-edit mission compiler now has a separate
read-only GitHub protected-environment review lane. It does not change R1's
individual task approvals or enable autonomous dispatch.

After infrastructure review and merge, prepare the R1 mission scope JSON with
the current main SHA, bounded expiry and up to three unique documentation edits.
Create an owner-authored public issue titled exactly
`Autonomous mission: <mission_id>` with only that JSON in its body. Never include
secrets. Run **Autonomous mission grant (observation only)** on main with the
issue number. Review the plan artifact before approving the existing
`autonomous-turn-owner` environment with the exact comment shown by the plan.
A successful grant workflow records owner review, not a completed development
turn. It uses read-only repository permissions and no publisher credential.

Closing the issue revokes the grant; reopening does not restore it. A new issue
and protected review are required. Expiry, changed scope, missing/incomplete
event history, changed reviewer configuration, rejected/duplicate review,
wrong run, or rerun hold. A future controller must pin the original trusted
control SHA and scope digest, re-read the original GitHub review and current
revocation handle at every privileged effect, and independently verify prior
merges and atomically consume queue steps. GitHub issue history is not a signed
ledger. Concurrent revocation versus a remote mutation is not atomic.

The observation artifact is not a transferable authorization token. No R1
approval is bypassed by this PR. Next: durable step consumption in the existing
R9/R10 queue, then a separately reviewed controller wiring this evidence into
the bounded lane and real field qualification.

Tests: `python -m pytest -q server/tests/test_autonomous_mission_grant.py`.
Synthetic tests do not prove the real GitHub environment or API permissions.
