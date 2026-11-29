# S37i STATUS (W13, Python starts per run)

Worktree `~/Code/temp/cocolo-s37i`, branch `feat/s37i-w13-measure`, base `361cd993`. Not merged, not installed.

Counted by `tests/test_setup_w13_starts.py` (one full straight set-up through the REAL terminal driver: `bash setup.sh` in a pty, the stand-in `python3` logs every start).
Cost: about 6 s per run, no generated data.

| Requirement | Evidence | Result |
| --- | --- | --- |
| S37-W13 (at most 5, planned) | `test_a_full_straight_set_up_starts_python_at_most_five_times` | red at 18 (listing in the failure), now 17: expected failure until the design change below |
| S37-W13r (no new start, real pty driver) | `..._no_more_often_than_the_measured_floor` (<= 17) | green |
| S37-W13r (version check) | `VersionCheckLivesInTheWizardTests` (3) | green; red first: launcher still carried the check, wizard had none |

## Starts of one run (17 now)
| # | Start | Why it stays |
| --- | --- | --- |
| 1 | setup-wizard.py itself | the wizard |
| 2-4 | attest.py client-ranges, client-status codex, client-status claude | owner tools in their own isolated process (client runs bounded, signal unwind); `tests/test_s33g_setup.py` pins `owner_tool('client-ranges')` and `test_setup_wizard_source.py` pins `owner_tool("client-status", name`, and the fake clients intercept these argument lists |
| 5 | cli.py codex-session-scan | this clone's CLI, its own process |
| 6 | attest.py scratch | creates the host-private working folder; tests track the folder through this call |
| 7 | install.py install (preview) | the preview the owner confirms before anything is written |
| 8 | install.py install --apply | the write |
| 9 | setup-wizard.py --helper paths | bounded Git path listing in a child so a signal stops it |
| 10 | install.py commit (git tool) | the commit; Git runs only inside the installer's tool |
| 11 | install.py verify | install verification |
| 12-15 | cli.py learning-register, learning-status, learning-start-project-service, provider-observe | four different owner-CLI operations, each its own reply and exit |
| 16 | attest.py (billing step) | the billing attestation hand-off |
| 17 | install.py verify-bytecode | S13H-S9: the final proof must run in a fresh process with an empty memo; merging it would defeat it |

## Removed
- The launcher's `python -c` version check (setup.sh): moved to the top of `scripts/setup-wizard.py`, before the bytecode bootstrap. Same words, exit 1. `tests/wizard_direct_driver.py` no longer logs the simulated check line (harness only; no assertion changed).

## What reaching 5 needs (design change, owner decision)
Folding 2-4 into one owner-tool start and 12-15 into one CLI start is possible but changes the pinned argument lists (the tests above intercept them) and the one-operation-per-start owner CLI. Folding 1, 5, 6, 9 in-process would remove the isolation of the wizard from the helpers; 7/8/10/11/17 are separate steps the owner confirms or proves. About 12 starts is the floor without those. Needs the owner's call on the effects-layer redesign the W13 design note names.
