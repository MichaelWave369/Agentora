# No More GMED R5: ordered mission watcher integration

Part of #124. The existing local R10 CLI now registers a reviewed mission and
accepts an explicit ordered scope in its existing tick/watch commands.
No additional process or database is introduced.

After a real protected grant observation, register the exact scope artifact:
```sh
python scripts/fleet_r10_r1.py register-ordered --scope mission-scope.json --issue ISSUE --grant-run RUN --control-sha CONTROL_SHA
python scripts/fleet_r10_r1.py tick --ordered-scope SCOPE_SHA256
python scripts/fleet_r10_r1.py watch --ordered-scope SCOPE_SHA256 --dispatch
```

The first command does not authorize execution. The second can admit a local
request and reconcile evidence but cannot dispatch; the third requires the
existing owner dispatch and read tokens, local RepoNerve and explicit opt-in.
One unused eligible Agentora event per turn is required. No unrelated request
is dispatched in ordered mode; existing fairness and reconciliation remain.
Linked tasks have a fresh grant check before the existing submission fence and
again before the POST. A revoked grant holds the task. A race with a remote
mutation remains possible, and an already dispatched R1 run still uses its
individual protected owner approval, not this scope grant. Closing the issue
cannot cancel an in-flight R1 run; cancel it separately if required.

This is a local runtime integration, not the hosted ledger migration requested
in #124. No change to the existing protected R1 publisher or merge gate.
No automatic approval or real uninterrupted mission is claimed. Tests use
real SQLite and synthetic GitHub records; actual field qualification remains.
