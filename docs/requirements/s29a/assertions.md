# S29a assertion ledger

No existing assertion was changed or removed. New test modules: `tests/test_linux_limits_check.py` (unit, fakes) and
`tests/test_linux_limits_probes.py` (integration, runs the probe programs locally at tiny sizes).
`tests/test_ci_stages.py` is unchanged: its assertions read only the existing jobs, which are untouched.

## Round 2 (decision 465): fixture and assertion changes in this unit's own, not yet merged, tests
Round 1 (c8852461) accepted results the review showed prove nothing. Old -> new, reason: the cap must be attributable.
- `ENFORCED["memory"]`: `mib 56`, exit 137, OOMKilled -> `mib 60`, exit 137, OOMKilled and `oom_kill_events=1` (progress near the cap).
- `ENFORCED["pids"]`: `count=30 error=EAGAIN` -> same plus `pids_current=32, pids_max_events=3` (saturation at the cap).
- `ENFORCED["disk"]`: `written=8 MiB error=ENOSPC` -> `fstype=tmpfs total=8 MiB avail=8 MiB written=8 MiB error=ENOSPC`; `NOT_ENFORCED["disk"]` likewise gets the tmpfs fields (total 64 MiB).
- `test_S29a_1_memory_killed_past_the_cap_is_enforced`: `mib 8`, exit 137 with no OOM flag was "enforced" -> now `mib 48` with `oom_kill_events=1` only (events without the podman flag still count); exit 137 alone is "unknown".
- `test_S29a_2_pids_forks_past_the_cap_are_unenforced`: the EAGAIN-past-cap case now supplies `pids_current`/`pids_max_events`.
- `test_S29a_3_disk_writes_past_the_cap_are_unenforced` and `..._other_errors_and_refusals`: result lines use the new `fstype= total= avail= written= error=` format (probe output changed).
- `test_linux_limits_probes` disk tests: expected output line changed to the same format.
New: `ReviewRound2FalsePassTests` (the three review reproductions), memory/pids/disk table tests, `read_counter` and RealEnv cgroup-read tests, pids hold-mode probe test.

## Round 3 (confirm NOT-READY on 02eae4ce): fixture and assertion changes in this unit's own, not yet merged, tests
Reason for all: a claim now needs positive, attributable, readable evidence from the capped cgroup (`CgroupEvidence`:
the level at or below the container's `CgroupPath` whose limit equals the cap, counters before and after a live
handshake); the round-2 fields `oom_kill_events`, `pids_current`, `pids_max_events` are gone. Old -> new:
- `ENFORCED["memory"]`: `mib 60`, exit 137, OOMKilled, `oom_kill_events=1` -> `killed signal=9 mib=56`, exit 0,
  OOMKilled False (the probe's child is killed, not the first process), evidence memory.max == cap, oom 0->1,
  oom_kill 0->1, memory.peak == cap.
- `ENFORCED["pids"]`: `count=30`, `pids_current=32`, `pids_max_events=3` -> `count=31`, evidence pids.max == 32,
  pids.events max 0->3, pids.current 1 before -> 32 at saturation (the product's gate wrapper execs the probe: 1 task).
- `test_S29a_1_memory_killed_past_the_cap_is_enforced`: "oom_kill_events=1 without OOMKilled is enforced" -> "cgroup
  evidence without OOMKilled is enforced"; added: OOMKilled with no cgroup evidence is "unknown".
- `test_S29a_2_pids_forks_past_the_cap_are_unenforced`: EAGAIN-past-cap case gives `tasks_saturated=73` (was
  `pids_current=73`); status unchanged ("unenforced").
- `test_S29a_1_memory_needs_progress_near_the_cap`: `mib 4` with OOM evidence was "unknown" (half-cap heuristic) ->
  `killed signal=9 mib=4` with memory.peak at the cap is "enforced" (heuristic dropped, as the confirm asked: "near the
  cap" is the cgroup's measured usage); `""` unknown, `mib 200` unenforced, no event rise unknown are kept; added:
  memory.peak 8 MiB is "unknown".
- `test_S29a_2_pids_must_saturate_...`: table key (pids.current, events max) -> (pids.current at saturation, events
  max rise, pids.current before); the same five rows and statuses.
- `RealEnvLogicTests.test_S29a_1_the_memory_probe_reads_the_capped_cgroups_oom_kill_count_while_it_runs` (one read,
  oom_kill 1 -> enforced) -> `..._reads_the_capped_cgroup_before_and_after_the_kill_through_a_live_handshake`
  (baseline 0 then 1, peak, a parent with oom_kill 9 never read; order ready -> go -> held -> release).
- `test_S29a_2_the_pids_probe_is_released_only_after_the_cgroup_was_read_at_saturation`: `(32, 4)` from one read,
  `command[5] == "hold"` -> evidence before {max 0} / after {max 4} (event in crun's leaf, kernel 6.8), tasks 1 -> 32,
  steps ready -> held -> released, `command[:4] == (python3, -c, PIDS_PROBE, /workspace)`.
- Probe tests: memory "done 16" and pids "count=3 error=" assertions kept; the invocation changed (folder first, go and
  release written up front). `test_S29a_2_pids_probe_in_hold_mode_waits_for_the_release_file_then_ends` (30 s timed
  hold) -> `test_S29a_2_pids_probe_forks_only_after_go_and_holds_its_children_until_released` (no fork before go, still
  holding 1 s after saturated, ends only on release, no timed wait).
- Removed from `scripts/test-requirements.json` by hand (the generator only adds): the two renamed checks above.
- `scripts/test-timings.json` `root:test_linux_limits_probes` 1.0 -> 3.0 (measured; the handshake tests wait 1.3 s each).
New: `ReviewRound3FalsePassTests` (the confirm's four counterexamples and variants), the capped-level RealEnv test, the
no-handshake RealEnv test, memory probe kill-report and handshake tests, the linux-limits SHA-pin workflow test.
