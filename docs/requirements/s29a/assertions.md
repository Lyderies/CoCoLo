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
