# Living Armada R4: bounded continuous ordered mission qualification

Agentora #124 / PhiMadaPrime #65. The previous mission #188 produced two
merged steps, then the next observed scheduled controller run held at
MISSION_EXPIRED. Original grant artifacts for run 46776150973 have
retention ending 2026-12-09 UTC; historical verification is separate.
No conclusion is drawn about the reason for missing earlier schedules.

The optional continuous controller reuses the existing ordered standing
lane and its live verification and submission fences. One owner-started
workflow session supervises up to three exact docs edits, using the
existing exclusive concurrency group. Polling is serial, at 60 seconds,
maximum 36 ticks / 45 minutes (workflow hard limit 55 minutes).
A tick is not a retry: it independently verifies original evidence and
may advance only to the next unfenced task. Errors, uncertainty, unexpected
state, conflicting progress and budget exhaustion stop the session.
No automatic retry, repair, new permission, scope widening or grant renewal.

## Field qualification (owner-controlled, not performed by this PR)

1. Preserve #188 and its evidence. Inspect the registered mission vars,
   disable the old standing lane and remove stale registration only after
   separate owner approval. Do not delete fences.
2. Freeze three distinct existing docs edits at the exact reviewed current
   main (after this PR merges). Validate all source hashes, patch limits
   and scope digest. Use the existing maximum 24-hour window, never extend it.
3. Create a fresh exact owner-authored mission issue and obtain one genuine
   successful protected mission grant. Review the original scope artifact
   and exact digest before approving. No per-task owner approvals.
4. Configure the existing six ordered mission variables from the reviewed
   grant plus AGENTORA_ORDERED_MANUAL_SESSION_ONLY=true. This flag prevents
   ordinary scheduled/one-shot controller advancement while the registration
   is present. Enable standing/ordered only after all checks; the flag alone
   grants nothing. Keep the issue open for the authorized session.
5. Run Fleet R10 Hosted Docs Dispatch once on main, continuous_ordered=true,
   diagnostic_only=false. Do not concurrently launch another controller.
   The job requires the original owner actor, explicit manual mode and
   standing enablement. The old scheduled behavior is unchanged when the
   manual-only flag is unset.
6. On any hold, cancel if still running; close the issue to revoke and
   disable the two enable flags before inspecting. Do not rerun a failed
   session or reuse an expired grant. Closing the issue is the existing
   live revocation handle; changing Actions variables alone may not affect
   a running job's frozen environment. Remote in-flight effects cannot be
   atomically cancelled.
7. Independently reconstruct original grant, all three task/run links,
   exact-head push/PR CI and merge parents with R2. Record all IDs and
   verify individual owner authorization jobs were skipped. Disable the
   registration after acceptance. Product/deployment acceptance is separate.

This is a qualification transport increment, not evidence of a completed
live mission. The GitHub scheduler is not relied upon for progress inside
the bounded session. Hosted runner failure, API quota or missing evidence
can still stop it. Existing R1 authorization and merge gates are unchanged.
