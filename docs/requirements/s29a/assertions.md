# S29a assertion ledger

No existing assertion was changed or removed. New test modules: `tests/test_linux_limits_check.py` (unit, fakes) and
`tests/test_linux_limits_probes.py` (integration, runs the probe programs locally at tiny sizes).
`tests/test_ci_stages.py` is unchanged: its assertions read only the existing jobs, which are untouched.
