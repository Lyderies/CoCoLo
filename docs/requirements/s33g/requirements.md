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

## Round 2 review sub-requirements (before regressions/code)
- S33G-H1: Healthy subscription usage events stay in memory; real refusals and paid usage fail diagnostics.
- S33G-M1: A schema or frame failure leaves unproved containment unknown and names the failing check.
- S33G-M2: Owner records bind version, executable fingerprint and date; stale or insecure evidence never says Safe.
- S33G-M3: Advisory containment is plainly unproved; successful checks can pass without banning a provider.
- S33G-M4: Every wizard test client diagnostic uses guarded fake executables, including client-ranges.
- S33G-L1: An exclusive minor boundary does not warn throughout a range confined to that minor.
- S33G-L2: Unsupported versions require a patch, not an ineffective check-client rerun.
- S33G-L4: Generic diagnostics use neutral workspace API and exclude the project from executable resolution.
- S33G-L5: Invalid check-client deadlines produce a fixed error without a traceback.

## Round 3 review sub-requirements
- S33G-M5: Read diagnostics use a bounded executable digest cache keyed by resolved path and stat identity (device, inode, size, mtime_ns, ctime_ns). Only owner check-client creates hash evidence. Reads never hash, including on identity changes or cache misses; changed identities say not checked for this version. Persisted owner identities support service restarts. Record reads and provider iteration obey the call deadline.
- S33G-L6: Advisory rows outside the reviewed range plainly say they are outside; they never say reviewed range governs use.
