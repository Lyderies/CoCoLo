# G4 F1: denied claim admission release

Existing requirement GL-ID-5 (BLK-9, sub-gate 4.6), from
`docs/requirements/s26/GO-LIVE-REQUIREMENTS.md`: a claim that was sent and
then denied, with no dispatch, releases its login admission reservation at
once, without waiting for launcher close.

Verify first using
`tests.test_golive_identity.DeniedClaimReleaseTests.test_denied_claim_without_dispatch_releases_the_login_reservation`.
If it already passes, temporarily remove the relevant `project_driver.py`
release calls, require this unchanged test to fail, restore the original
source, report the evidence and stop. No new requirement ID, test assertion
change, runner activation or commit is authorized by this unit.
