# F4d assertion changes (GL-CON-5)

No existing functional test assertion is changed, removed or weakened. The initial implementation needed no lifetime-cap re-pin; Fix round 1 combines two source-site checks and records the pre-approved registry re-pin below. The original five additive tests pin the following old -> required behavior:

- H-G4F4-4: `[removed]qrstuvwx` -> exactly `[removed]` at every split, both credential orders, with and without safe surrounding prose.
- H-G4F4-1: 1,000 `_resolve` calls and growing carry slots for 1,000 empty frames -> zero calls and one retained slot; exact final output and cleared accounting remain required.
- H-G4F4-2: 19,998,004 characters normalized over 10,000 input characters -> fewer than 200,000 (20 times input); exact safe text preserved.
- H-G4F4-3: 48,016,028 JSON output characters sized on 493b724cd for 4,000 source characters -> fewer than 120,000 (30 times input); exactly 2,000 replacement markers. The accepted 497251d25 already passes this budget; retain its batch implementation.
- H-G4F4-5: an encoded credential overlapping the longer raw credential `encoded[-16:] + 'Z' * 40` leaked on 493b724cd -> exactly one marker, direct and every streamed split, both credential orders. This replaces no earlier reverse assertion; the previous non-discriminating case remains.

Catalogue re-pin: SHA-256 d89be61982fc49633d188f480ade5e3e3b8ad2eb2cb4f45fcec50a5922bf5388 -> 3843530d2e489734bb12e59861148bfe1ae6bedb2dc206867e3c03edeecb16bf, adding the five checks to existing GL-CON-5. No new module, requirement ID, layer, stage or timing entry is needed.

## Fix round 1 (2026-12-18)

Seven additive regression tests; no existing functional assertion was weakened or removed.

- Overlapping starts: whole/streamed 17 `a` characters with a 16-`a` fake credential, `[removed]a` -> exactly `[removed]`.
- Original short-encoding evidence: fake credentials `?` and `abcdefghijklmnop!P`, frames `abcdefghijklmnop!P`, `w==!`: refusal/lost evidence -> exactly `[removed]!`.
- Auth carry: 80,601 cumulative slot visits for 400 continuation frames -> fewer than 12,000; more than 380 frames must drain before finish.
- Cyclic credential retention: 641,600 original characters rescanned for 3,200 input characters -> fewer than 96,000; exactly one marker and preserved delimiter.
- Third discriminating CPU budget: 14,487,500 suffix characters copied on BOTH 68fdd2578 and accepted 497251d25 -> fewer than 580,000 for 29,000 input characters. The prior inherited raw-sizing test remains unchanged; this new auth-occurrence test supplies the missing accepted-base discrimination.
- Deferred shape prose: ` [removed]!` -> `see [removed]!`.
- Uppercase percent/Unicode escapes: full credential leaking at cuts inside uppercase hex escapes -> exactly `[removed]` at every split.

Catalogue re-pin for these seven checks: SHA-256 `3843530d2e489734bb12e59861148bfe1ae6bedb2dc206867e3c03edeecb16bf` -> `5c2568fe7ed6731f342cb4596232fb99d7566c2443a9b785dbbaa09bb0a4465d` (existing GL-CON-5; no new module or requirement).

Pre-approved lifetime-cap registry re-pin: `result_scrubbing.py::_resolve.checks` **3 -> 2**. The two separate comparisons with `MAX_AUTH_DOTS` now share one source line/one refusal branch; both cases still refuse at 16 dots. The truncated-prefix check and existing past-limit tests are retained. The first full run demonstrated the expected static guard failure before this metadata correction.
