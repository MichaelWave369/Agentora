# Living Armada R2: historical ordered merge evidence

Part of Agentora #124 and PhiMadaPrime #65. The read-only R1 index is
supplemented by an independently reconstructed historical prefix. The
observer reuses original protected grant artifact and job checks, exact
owner review, original task compilation, frozen R1 plan, exact-head
push and pull-request CI, complete Git tree and merge-parent verification.
It also checks that each authorization follows the previous merge and the
original grant, and each actual merge is inside the original scope window.
Only the pure historical compiler uses the original creation timestamp.
No live grant check is backdated. Both API adapters expose GET only.

Example for expired mission #188 (original grant run identified by source
and workflow; digest and control SHA must still be independently verified):

```sh
PYTHONPATH=scripts:server python scripts/fleet_r10_ordered_history.py \
  --issue 188 --scope-sha256 6a99f9a50001d2524b1be3155dc73fbf97a8d4b46e79bbb0def834e92659c262 \
  --grant-run 46776150973 --control-sha 6b490588c16427ffa8643440b277e8041fc7c2d5
```

Use existing least-privilege read credentials (including original Actions
artifacts/reviews, repository/check/PR/issue and environment visibility).
Never send a token to the office. Output is a non-atomic, redacted
observation, not a signed receipt, authorization, or product certification.
A run link alone never counts as a merge. Missing/expired artifacts, changed
environment, revoked/closed issues (R2 conservatively refuses them),
incomplete evidence and changed indexes HOLD. R1 index-only remains
available for revoked missions. The result verifies a prefix, not current
main HEAD, deployment or completion of the entire mission. No scheduler,
workflows, permissions, merge gates or live authorization changed.
Synthetic tests exercise orchestration and refusal paths; a separate real
historical CLI run is required for field qualification. No real run claimed
by this increment. The next UI should distinguish imports from trusted
independent verification and display stale/expired/held state.
