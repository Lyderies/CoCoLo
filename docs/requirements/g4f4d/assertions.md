# F4d assertion changes (GL-CON-5)

No existing test assertion is changed, removed or weakened. The pre-approved assertion re-pin is unnecessary: lifetime-cap source-site counts remain unchanged and all seven guard tests pass. The five additive tests pin the following old -> required behavior:

- H-G4F4-4: `[removed]qrstuvwx` -> exactly `[removed]` at every split, both credential orders, with and without safe surrounding prose.
- H-G4F4-1: 1,000 `_resolve` calls and growing carry slots for 1,000 empty frames -> zero calls and one retained slot; exact final output and cleared accounting remain required.
- H-G4F4-2: 19,998,004 characters normalized over 10,000 input characters -> fewer than 200,000 (20 times input); exact safe text preserved.
- H-G4F4-3: 48,016,028 JSON output characters sized on 493b724cd for 4,000 source characters -> fewer than 120,000 (30 times input); exactly 2,000 replacement markers. The accepted 497251d25 already passes this budget; retain its batch implementation.
- H-G4F4-5: an encoded credential overlapping the longer raw credential `encoded[-16:] + 'Z' * 40` leaked on 493b724cd -> exactly one marker, direct and every streamed split, both credential orders. This replaces no earlier reverse assertion; the previous non-discriminating case remains.

Catalogue re-pin: SHA-256 d89be61982fc49633d188f480ade5e3e3b8ad2eb2cb4f45fcec50a5922bf5388 -> 3843530d2e489734bb12e59861148bfe1ae6bedb2dc206867e3c03edeecb16bf, adding the five checks to existing GL-CON-5. No new module, requirement ID, layer, stage or timing entry is needed.
