# Assertion accounting

No assertion in a pre-existing test file was changed or removed.
Only the new S35 test module was authored and refined. Its S4 fixture meets the
existing minimum-response policy before checking soft rollover; its collector
fixture enforces no ledger query during a health pass; registration assertions
require one combined check per project. The initial red file includes duplicate
inherited tests; the final module shares fixture methods without inheriting tests.

`lifetime_caps.json` gains the new project-snapshot validation site and its
past-limit test. No existing site entry or existing assertion is weakened.
`test_runtime_release` is left untouched: its inherited unbumped runtime digest
is a primary batch step already recorded by S34/decision 555.
