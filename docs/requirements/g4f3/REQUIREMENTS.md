# G4 F3 requirements

At sub-gate 4.10, the Claude container probe must finish the launcher's login
lease after HM-1 removes the orphan and the probe obtains OS proof of its death.
The lease must remain active while the container is running.
See [GL-CUS-8](../s26/GO-LIVE-REQUIREMENTS.md#f-custody-deadline-and-cleanup) and
[blocker 12](../s26/GO-LIVE-BLOCKERS.md).

The named dispatch test must pass on the original probe, fail at the lease
assertion when the probe skips the finish call, and pass after byte-for-byte
restoration. The test must exercise the production probe and HM-1 with fixture
engine dependencies. G2 must separately exercise the same path on a real
Claude container.
