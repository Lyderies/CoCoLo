# Runner acceptance and package identity

The U14 batch checks reproduce loss of the busy retry message and replacement of existing accounting state. A runtime correction requires a distinct version under the one-record-per-version rule.

- RuntimeReleaseTests, S47D-F2 and UPD-0888-4 move the current version from 0.8.96 to 0.8.97. Extend the ordered suffix from four releases to five, retaining each previous version. Keep the 0.8.96 digest as a literal and require the new runtime to differ. S47D-F2 now checks the current digest at 0.8.97.
- RS-B-B4t-3 and RS-B-B4t-9 move the upper bound of the older-release loop from 0.8.96 to 0.8.97 to include 0.8.96. The archived 0.8.69 takeover must now persist and verify a floor of 0.8.97 in place of 0.8.96.
- All previous release records, busy and accounting assertions, gate checks and activation settings are preserved.
