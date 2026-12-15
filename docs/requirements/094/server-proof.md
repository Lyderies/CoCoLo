# Real socket before backup

The original external launch failure remains recorded on the evidence branch.
The proposed setup for the original named case supplies the existing production CollectorServer with a disposable
LearningLedger as in the health contention suite. A dedicated host thread
owns that ledger until real shutdown. No child is launched for the initial
server. The test does not assert external startup compatibility. No session
lookup, launch policy, collector client, health response or stop is replaced.

Both paths share the original assertions verbatim from first health check
through real backup, archived source, destination contents, live registration
and repeat. The added case also requires successful server thread completion.
The deadline is a failure, never a successful simulated stop. Failure cleanup
runs after the observed registration path. Real historical releases, process
lifetimes outside this fixture and the external startup refusal remain separate.

The supplementary pre-existing case also calls the original ensure_collector
before all shared assertions. That call checks authorization and the live
server response. A separate attempt with the same store and no server
retains the exact native session refusal, requiring unchanged database bytes,
signer digest and absent destination, socket, staging and archive. The original
case still fails at the external launch request on this branch.

## Proposed alignment for independent decision

Keep the original registration case, preparing a serving ledger before
ensure_collector. Keep the external start request with no existing server in
the independent refusal case. No product change. The original operation and
all assertions remain. The backup observation through the idempotence check
was compared byte-for-byte with the preceding stopped-case branch. External
startup of a new service on an unmoved store remains unsupported by these
results, as does compatibility with a specific older executable.
