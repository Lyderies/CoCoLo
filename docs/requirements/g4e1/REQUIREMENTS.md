# G4 E1 requirements (sub-gate 4.7)

Source: `docs/requirements/u21c2/STATUS.md:600` activation register,
its round-1 security items, and the E1 builder brief (2026-12-17).
Runner remains OFF. Fix round 1 authorizes tests-first commits through tools/commit.sh.

- UAB5: `egress_proxy.RecordLog._append` must check every `os.write`
  result. A short write must be completed or refused; it must never silently
  report a partial JSON row as successfully recorded. A failed prefix must be
  rolled back under the writer lock so a later successful row remains readable.
- UAB1: a non-timeout `OSError` while recording a provider completion must
  produce a refusal row preserving completion context and set the owning
  run's `audit_required` flag.
- UAB3: every post-send outcome following an upstream exchange, including
  timeout, retirement, deadline cancellation and non-2xx response, must leave
  a completion record. Completion is decided under the lifecycle mutex; file I/O must run outside it. Mark completion recorded only after a retained main or refusal row; failed recording remains retryable by the other participant. Evaluation exceptions must still produce error completion evidence.
- D1854: retirement racing a send must neither lose the completion record
  nor admit a send after retirement. An admitted-operation may physically start sending after retirement only if its admission preceded retirement under the shared lifecycle mutex.

Implementation follows failing tests, one per clause/outcome above, then
green validation. The primary commits red then green. Existing assertions
must not be weakened. Round b authorizes `egress_proxy.py`, `login_proxy.py`
and their tests, plus ONLY `container_launch.py`'s `TrustedRunOwner.record_attempt`
and its direct helpers. `machine_for` and all other launcher regions are excluded.
The builder commits regression tests before runtime fixes in this round.

Completion evidence describes an attempted upstream exchange, including an
uncertain outcome after cancellation; it does not imply a successful provider
response. A refusal after send must retain that evidence before returning.
Retirement must close send admission under the lifecycle mutex while cancellation
and blocking upstream I/O remain outside it, preserving bounded stop behavior.

Named validation: affected proxy test modules,
`tests.test_golive_proxy_transport`, `tests.test_lifetime_cap_guard`, and
the builder-rules mandatory `tests.test_golive_activation`, through the
control repository's `tools/run-tests.sh`. Primary owns re-pins and native
acceptance evidence.

Fix-round merge bar: failed rollback refuses subsequent appends under the writer lock/flock. A blocked recorder cannot delay retirement beyond the stop deadline. Judge operation success against its deadline before logging latency; deterministic event schedules must prove caller recording while the worker remains pending and exactly once after late completion.
