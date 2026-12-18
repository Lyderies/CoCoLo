# U5 assertions — round 1

No existing assertion was weakened. One old behavior conflicts with accepted GL-CUS-2 and is replaced:

| Test | Old | New | Reason |
|---|---|---|---|
| `test_container_launch_journal.ContainerLaunchTests.test_dec49_a_podman_without_the_run_time_limit_starts_it_without_and_says_why`, now `test_u5_a_podman_without_the_run_time_limit_refuses_before_create` | start succeeds; exactly one create with no timeout flag; backstop starts `skipped`, contains `3.4.2`; journal equals `started` | `assertRaises(ContainerLaunchRefused)`; reason exactly `start_check_failed`; message contains `independent deadline` and `3.4.2`; create commands exactly `[]`; journal equals `intent` | GL-CUS-2 and D-U0 require refusal before delivery when effective timeout is unsupported and no verified independent watchdog exists. This deliberately supersedes Decision 49's admitted-launch fallback. The unsupported-version detail remains pinned. |

Fixture only (no assertion removed or changed): `test_container_runtime.FakePodman` now models engine StartedAt,
ConmonPid, Config.Timeout and the engine host's conmon cmdline/status. Manually inserted running containers default to a
60-second synthetic timeout; never-run containers report Config.Timeout 0. Actual create arguments override
the running default. This supplies the new effective-enforcement
read-back to existing healthy-container tests; fault tests override or remove it explicitly. Low-level runtime
probe tests retain all Decision 49 assertions, since they have no admitted task/session deadline.

All new U5 assertions are additive. Existing socket, process/boot and runtime-version assertions remain unchanged.


## Round 2 — B1

No pre-existing assertion was changed or removed this round. The original HM-1 regression test,
all GL-CUS-2/4 tests from round 1, and socket/process/version expectations remain unchanged.
Both new B1 tests first failed with AssertionError because live-owned exited containers were removed.

One expectation in a newly added test was corrected during this round (no production cap changed):

| Test | Old | New | Reason |
|---|---|---|---|
| `test_golive_orphans.IndependentDeadlineCleanupTests.test_live_instances_keep_running_and_exited_containers_until_stop_pending` | after marking eight owned entries stopping, one sweep equals eight `orphan_removed` findings | first sweep equals four `orphan_removed` plus `orphans_waiting`, exactly four containers remain; second sweep equals four `orphan_removed`, then inventory is empty | The existing HM-1 cap permits four stops per pass. The initial new-test expectation incorrectly required bypassing it. All eight removals and the exact intermediate inventory and findings remain asserted. |

Fixture correction in that same new test: nonexistent `journal.container_tokens()` -> explicit
(journal, identity) pairs captured during setup. No assertion changed for this fixture repair.
Round-1 unsupported-engine admitted launch -> refusal remains the only changed pre-existing test behavior.


## Fix round 1 — u5-fix1 (H1, M1–M5, L1)

No existing assertion was weakened or removed. One exact timeout expectation is revised to the accepted M2 contract:

| Test | Old | New | Reason |
|---|---|---|---|
| `test_container_launch_journal.ContainerLaunchTests.test_the_deadline_is_set_on_the_container_and_checked_at_start` | timeout in `(42, 43)` | timeout in `(32, 33)` | M2 reserves the named 10-second startup allowance inside the original 42.2-second deadline. The same two-value tolerance is retained; timeout presence/count and kind-label assertions are unchanged. New delayed-start and excessive-startup tests separately pin admission and refusal without deadline extension. |

L1 wording: “Manually inserted containers default to a 60-second synthetic timeout” ->
“Manually inserted running containers default to a 60-second synthetic timeout; never-run containers report
Config.Timeout 0.” The fake only assigns its timeout when `_run` executes; no fake behavior changes for L1.

Fixture additions (no assertion changes): `FakeHostFiles.time_ms` supplies synthetic engine time;
`MachineFake` answers the read-only `date +%s.%N` command through its existing machine transport.
All socket/process/boot/version assertions remain unchanged. New tests are additive.

New-test corrections within this round: the L1 documentation path initially used the package root, then was
corrected to the repository root (the initial FileNotFoundError is not red evidence). The M5 helper's redundant
`[] == []` pre-recovery check was strengthened to `entry['outcome'] is None`, proving no premature settlement.
M5 red evidence is a deliberate, temporary removal-loss mutation (`_remove` returns without issuing rm),
not a claim that the accepted cleanup implementation originally failed those new crash tests. The mutation
was removed before the green run; the crash tests exercise existing cleanup/recovery without production changes.

Clock-fixture correction: fixed synthetic times are quantized to whole seconds before constructing both
StartedAt and the engine sample. Mixing nanosecond integers with microsecond ISO timestamps could round the
start a fraction of a microsecond beyond the frozen engine sample. No assertion or production clock check was relaxed.
