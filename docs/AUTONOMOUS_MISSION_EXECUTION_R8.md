# No More GMED R8: opt-in standing-grant execution lane

Part of #124. The existing R1 workflow now has two mutually exclusive
authorization jobs. Default tasks still require the protected per-task owner
review. A hosted ordered request can select standing_mission only if the
owner has explicitly enabled the ordered mission and standing execution.
The standing job re-reads the original protected mission approval, frozen
scope, exact run link and task, verified prior merges, source and expiry.
It cannot approve a deployment. An invalid or missing grant holds; no
fallback to a less strict path. Workers remain credential-free.

The publisher, observer and merge gate independently re-read the same
evidence using a separate GitHub workflow token; the App publisher still
triggers normal CI and the existing ruleset and exact-head checks apply.
Standing missions are docs-only exact edits, with zero repairs. No code
review or branch protection is bypassed. Historical ordered readback
recognizes the distinct successful standing authorization job only inside
the reconstructed mission chain; generic R1 readback remains strict.
The original GitHub issue remains the revocation handle. Closing it holds
subsequent verified effects; no remote atomic cancellation guarantee.

**Do not enable until reviewed and CI green.** Configuration remains off
by default. In addition to R6's exact mission variables, setting
AGENTORA_ORDERED_STANDING_ENABLED=true permits the existing hosted controller
to request the standing lane. It must still have a genuine protected grant
and AGENTORA_ORDERED_MISSION_ENABLED=true. Do not manually dispatch or
delete fences to recover a lost result. The existing link race permits
bounded read-only waiting; a missing link holds. A failed grant or CI
does not retry a POST. No live qualification is claimed.

Field qualification: with a new scope at current main, run one protected
grant and three exact documentation edits, verify all original jobs and
merge parents, confirm no per-task review was submitted, then separately
test rejection/revocation on a new scope. Disable standing mode on failure.
Existing PhiMada receipt consumers and local R9 readback may hold on the
new authorization kind; do not claim verified UI completion until updated.
