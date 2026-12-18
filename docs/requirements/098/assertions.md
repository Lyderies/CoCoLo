# Runner acceptance and package identity

The U14 batch checks reproduce loss of the busy retry message and replacement of existing accounting state. A runtime correction requires a distinct version under the one-record-per-version rule.

- RuntimeReleaseTests, S47D-F2 and UPD-0888-4 move the current version from 0.8.97 to 0.8.98. Extend the ordered suffix from five releases to six, retaining each previous version. Keep the 0.8.97 digest as a literal and require the new runtime to differ. S47D-F2 now checks the current digest at 0.8.98.
- RS-B-B4t-3 and RS-B-B4t-9 move the upper bound of the older-release loop from 0.8.97 to 0.8.98 to include 0.8.97. The archived 0.8.69 takeover must now persist and verify a floor of 0.8.98 in place of 0.8.97.
- All previous release records, busy and accounting assertions, gate checks and activation settings are preserved.

## GL-CUS-1 assertions

No existing assertion changed or removed. Each matrix adds a comparison between the enclosing set of fixture owners and the active set at each completed subcase boundary.

The test fixture also asserts that the individual cleanup stack succeeded, including on exceptional exits. All original lease assertions remain.

## S39A-1, S39A-3 and RS-B-B4t-8

No original assertions changed or removed. Add owner set equality after the evaluation and takeover fixtures and at each rollback example boundary.

The three cleanup callbacks also check the success result of doCleanups. No product or helper implementation changes.

## S39B-5 and S39B-7

Add fixture owner restoration assertions at sequential lifecycle, moved routing and caller boundaries. Keep every existing assertion and scenario.

The three cleanup callbacks also check the success result of doCleanups. No product or helper implementation changes.

## GL-CUS-3 and GL-CUS-6 monitor boundary

No existing assertion removed or changed. One new started-run path checks the monitor classification, unchanged launcher ownership and deadline, retained resources, no early network release requests, then the existing single-reply and single-row checks over repeated recovery.

## E2ELEAK-2, DUPD1-U3 and VJ-1

One new process-tracking test checks the explicit Git environment, parent
ownership and retirement. No existing assertion changed. Original historical
upgrade journeys remain red until the handover can finish.
