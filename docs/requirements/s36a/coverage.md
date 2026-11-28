# S36a GL trace and pending ownership

Ported coverage means retained red assertions, not implemented behavior. The source
TRACE is expanded below to per-method links in `tests/requirements/s36a.json`.

| Design ID | Runner | Core API | Ledger | Owning step(s) |
|---|---:|---:|---:|---|
| GL-1 | 2 | 0 | 0 | S36b |
| GL-2 | 2 | 2 | 0 | S36c, S36d |
| GL-3 | 1 | 0 | 0 | S36d |
| GL-4 | 2 | 0 | 0 | S36d |
| GL-5 | 2 | 0 | 0 | S36d |
| GL-6 | 4 | 0 | 0 | S36d, S36e |
| GL-7 | 2 | 1 | 0 | S36c, S36d |
| GL-8 | 2 | 1 | 0 | S36c, S36d |
| GL-9 | 4 | 0 | 0 | S36d |
| GL-10 | 2 | 0 | 0 | S36d |
| GL-11 | 2 | 0 | 0 | S36d |
| GL-12 | 3 | 0 | 0 | S36d |
| GL-13 | 2 | 0 | 0 | S36e |
| GL-14 | 1 | 0 | 0 | S36e |
| GL-15 | 0 | 5 | 0 | S36c |
| GL-16 | 0 | 6 | 0 | S36c |
| GL-17 | 2 | 3 | 0 | S36c, S36e |
| GL-18 | 0 | 2 | 0 | S36c |
| GL-19 | 4 | 3 | 0 | S36b, S36c, S36d |
| GL-20 | 2 | 0 | 6 | S36f (graduated: all 9 tests green, see docs/requirements/s36f) |
| GL-21 | 1 | 0 | 0 | S36f (graduated) |
| GL-22 | 3 | 0 | 0 | S36e |
| GL-23 | 2 | 0 | 0 | S36e |
| GL-24 | 1 | 0 | 0 | S36e |
| GL-25 | 0 | 0 | 0 | S36g (terminal c0c71fd; excluded) |
| GL-26 | 2 | 2 | 0 | S36c, S36d |
| GL-27 | 2 | 3 | 0 | S36c, S36e |

Coverage: GL-1..24, GL-26, GL-27 (26 of 27 IDs), with GL-25 excluded.
Counts include secondary IDs explicitly quoted in source test docstrings, so columns
sum above the distinct 48 runner / 26 core / 6 ledger methods.

G0 does not add tests missing from the original sources or claim every subclause is
fully proved: for example the broad GL19 source prose says 3x every cap, while its
individual methods exercise the specific caps retained here. Later owners must keep
these assertions and supply any further design evidence in their owning steps.

S36e retains the explicit PLAN set GL-13/14/17/22/23. GL24 peer parity and GL27
runner pause/stop are also assigned to that integration step. G5 runner outbox and
stale collector checks are assigned to S36f, together with the six ledger checks.
