# F4d assertion changes (GL-CON-5)

Initial F4d and Fix round 1 changed no existing functional assertions. The explicitly requested Fix round 2 rule changes are recorded below. The initial implementation needed no lifetime-cap re-pin; Fix round 1 combines two source-site checks and records the pre-approved registry re-pin below. The original five additive tests pin the following old -> required behavior:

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

## Fix round 2 (D1849; GL-CON-5)

- Protected raw values: `test_b2_short_credentials_preserve_protected_fields_and_keys` changes successful delivery of protected `1`/proxy-user values -> fail-closed refusal. `test_b2_protected_refusal_threshold_is_eight_characters` changes seven-character protected values surviving unchanged -> refusal for every exact raw credential, including one character. Names retained for catalogue stability. This is the expressly requested protected-field rule.
- Close-time partial shapes: old original unconditional partial-shape removal -> round-1 rule `shape and not shape_spans` -> required removal iff the particular trailing shape is not covered by an existing shape span. An unrelated complete shape cannot exempt trailing `sk-abcd`. New whole closing-field and every-split assertions require `[removed]! [removed]`. This narrowed rule is recorded under pre-approved D1849.
- Third budget: historical source-line spelling test -> AST evaluation of real string slice lengths, independent of variable spelling or source line. The unchanged 580,000-character budget observes 14,487,695 copied characters on accepted 497251d25 (RED), including its quadratic suffix copies. A nonzero observation assertion prevents vacuous success.
- Whitespace auth: original repeated full rescans until aggregate refusal -> incremental separator accumulation, preserving original frames and ordinary short auth prose. Unresolved marker-plus-whitespace is limited to MAX_SECRET_BYTES (4096); excess refuses. Already resolved auth followed by whitespace must drain promptly.

- Long encoded matrices (`test_wrapped_base64_every_offset_and_wrap_position_on_both_result_paths`, `test_fix1_exact_wrapped_surfaces_at_every_split`, `test_fix1_exact_encoded_result_reaches_production_ledger`): ceil(start bits/6), floor(end bits/6) for long interiors -> floor(start bits/6), ceil(end bits/6) for every secret-bearing sextet, retaining context-only sextets and wraps. Complete terminal encodings still remove padding. All split, ledger, recording and callback assertions remain.
- Transport fixture `test_m3_login_values_encodings_and_h2_splits_on_both_transports`: unterminated ` end` -> explicitly delimited ` end.` in whole and split answers. The final `d` can now be the first boundary sextet of a long credential, so it must remain unresolved until the delimiter; the existing delivery/no-leak assertions remain.
- Lifetime registry `_refresh.checks`: 5 -> 4 (removal of the eight-character protected-matcher threshold); `_hold_auth_whitespace`: new per-stream count bound, past-bound refusal and fresh-stream recovery covered by the whitespace regression. Registry formatting and all unrelated entries preserved.

- Protocol-init delivery (new regression): an init version's trailing numeral becoming a possible encoded boundary prefix and blocking later frames -> resolve init fields as whole values immediately. This preserves the existing Claude init/delivery assertions and their original fixtures.
- Covered suffix delivery (new regression): a shape's already removed suffix blocking delivery as a new credential prefix -> emit the cleaned frame and retain the original covered suffix privately, charged to the same aggregate budget. Whole-field and continuation outputs remain identical; un-emitted coverage never suppresses a marker.
- `TransportResultTests` clears only the metadata worker's synthetic `COCOLO_TEST_UNIT_TOKEN`, as the existing other result fixtures do; credential and delivery assertions are unchanged.

- Private retained evidence additionally charges its identity/path and bookkeeping: 22 serialized bytes alone for a 512-character item identity -> at least the 2,013-byte stream-key charge plus source bytes. The additive regression is RED before this correction and requires complete cleanup and identical whole/split output.

Final Fix round 2 catalogue re-pin: `5c2568fe7ed6731f342cb4596232fb99d7566c2443a9b785dbbaa09bb0a4465d` -> `173dd99c1ba3a88c6046ae0feadd7b8ef65255f5e60de6b236bd694bfe7acf96`; twelve additive GL-CON-5 tests in the existing fix1 module, no new module or requirement ID. Generated twice byte-identically.

## 0.8.114 CI audit

F4d merge `72d8a4df6` took the audited Python tree from 8,386,218 to
8,396,575 bytes. The audit's aggregate source cap changes from 8 MiB to
9 MiB and its derived report cap from 16 MiB to 18 MiB. The compact full
report still covers the entire tree, and the existing bound and conformance
assertions still apply.
