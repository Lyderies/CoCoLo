# S33g T7 accepted requirements (before tests/code)
Authority: PLAN-0.4.0-v2.md S33g and §3b release scope; terminal TERM-15;
PLAN-0.4.0.md client-upgrade help (1600–1607).

- S33G-RANGE: installed provider catalogue owns client ranges; outside gets a plain patch-required warning; top of range gets an upgrade warning. For a minor-exclusive boundary (<0.170.0), the preceding minor (0.169.x) is the range edge; patch-exclusive/inclusive/exact bounds use their preceding/exact patch. Unknown versions stay unknown.
- S33G-CHECK: owner terminal check-client runs installed adapter checks for launch, result schema, containment and frames with one bounded deadline. Each check says passed, failed or unknown with plain fixed reasons; never claim safe from missing/malformed/failed checks. Tests use only fakes. Checking never widens admission ranges.
- S33G-READ: clients.get is read scope, reads canonical recorded diagnostics and versions without launching any client; terminal F4 shows range warnings and individual results. Missing evidence remains unknown. Read callers cannot start live checks.
- S33G-SETUP: setup presents range warnings using the same installed catalogue and trusted version diagnostic; tests fake every external call.
- S33G-OWNER: optional one-version trial is deferred (plan says optionally); owner-only, off by default, no override or admission bypass in this unit. Widening a reviewed range requires a COCOLO patch. Live acceptance is an OWNER step only.

No existing assertion changes, real provider/terminal/network/socket/.git operations or commits.

Production launch prerequisites are retained: host-private scratch, no API keys or managed
configuration, bounded output and production frame fences. Tests replace the process and scratch
boundaries. A catalogue revision change invalidates recorded check passes. Conformance fixtures
must enumerate the newly authorized read method while retaining every existing assertion.
