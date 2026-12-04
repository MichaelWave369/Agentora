# Living Armada R1: historical ordered mission index

This standalone GET-only observer is the first input contract for the existing
PhiMadaPrime Mission Board ([PhiMadaPrime #65](https://github.com/MichaelWave369/PhiMadaPrime/issues/65),
[Agentora #124](https://github.com/MichaelWave369/Agentora/issues/124)).
It is not a scheduler, new queue, standing authorization or recovery mechanism.

Run manually with an existing least-privilege GitHub read token in
`GITHUB_TOKEN` (contents/issues read); never place the token in a browser:

```sh
PYTHONPATH=scripts:server python scripts/fleet_r10_ordered_observation.py \
  --issue 188 --scope-sha256 6a99f9a50001d2524b1be3155dc73fbf97a8d4b46e79bbb0def834e92659c262
```

The digest must be obtained independently from the original approved scope,
not trusted just because it appears in a comment. The command checks the
historical scope shape, pinned digest, owner issue identity, bounded event
history and existing bot index grammar. It exports only fixed fields: public
repo identity, issue, scope digest, observation time, expiry, observed window
state, step numbers and run links. The report is a non-atomic observation,
not a signed receipt, not a verified grant or a verified merge chain. A
linked run is not evidence of success; a missing index is not proof no work
occurred. Expired or revoked histories remain inspectable without granting
new authority. API failure or ambiguous records returns a fixed HOLD code
and no success report. The public browser must treat imported snapshots as
untrusted and stale as appropriate.

No existing workflow, compiler, grant verifier, dispatch/merge policy, or
repository setting changes. The next increment will independently reconstruct
historical grant and exact run/CI/merge provenance and then integrate the
read-only projection into PhiMadaPrime. Do not repurpose historical time
for any effect-time checks. No live mission or product acceptance claimed.
