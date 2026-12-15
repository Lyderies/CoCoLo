# Upgrade tests

No existing assertion changed. Add the prepared collector selection check to
the historical installer fixture and a separate partial-install journey to
the real service scenarios. The latter records whether the test-only fault
actually fired. Keep the original rollback scenario and all its expectations.

Added separate preinstall authorization and owner report tests under the
approved pause after failed installation. No existing assertion changed.
Earlier running-successor assertions still apply after successful publication.

After a successful real installer update, require the unchanged collector
version with changed installed bytes to be refused. Restore the original
bytes and require selection to succeed again. No existing check changed.

## Local 0.8.100

The runtime must have its own version and digest. Before changing it, advance
the release pins in test_runtime_release, test_s47d_claude and
test_upd0888_older_install_bytecode from 0.8.99 to 0.8.100. The recorded
suffix grows from seven to eight versions starting at 0.8.93. Pin the old
0.8.99 digest explicitly and require a different new digest. The S47d
current digest equality now selects 0.8.100. In test_b4t_native_p69 the
expected floor and check_floor argument advance from 0.8.99 to 0.8.100.
In test_b4t_takeover_store the current floor advances likewise, extending
earlier-version coverage to 0.8.99. No prior version is dropped.

The validation inventory for update_takeover.py::installed changes from
one scanned index comparison to zero. The new explicit phase membership
permits account_done and installed only, so complete can no longer regress.
Keep the registry entry, crash test and scanner intact. No count-based
admission policy or threshold changed.

## Local 0.8.101

Apply the same release checks to 0.8.101 instead of 0.8.100. The suffix
now covers nine versions instead of eight. Keep the previous digest pinned
and distinct, and extend both current store floor checks to 0.8.101.

The running-child, owner recovery and journal limit tests previously
expected account_done from run. Require authorized there with no start,
then require the same durable account_done during installed and an installed
result. The fourteen interruption cases still cut at every original phase.
They now span both calls. Require one account_done and one collector start
across each interrupted attempt and retry. Setup must publish and verify
the project before the successor starts. A failed install must leave it paused.

## Local 0.8.102

Advance the three version checks, current digest selection and current
store floors from 0.8.101 to 0.8.102. Grow the release suffix from nine
to ten, keep 0.8.101 explicitly pinned and require a different digest.
Startup exclusion changes the runtime. Keep the earlier release intact.

Extend the disposable writer fixture with a private stamp and matching
digest. Keep all earlier assertions and add refusal cases for a missing,
different or changed writer and for loss after account_done.

The environment isolation fixture formerly left its setup writer open.
Close it before observing a detached launch. A separate test now proves
busy-writer refusal. No environment, health or launch assertions changed.

The delayed-launch timing fixture now closes its setup writer before
simulating startup. Keep the exact poll count, wait and launch assertions.
The collector exit fixture uses real disposable state and authorization
instead of an incomplete state object and mocked permission. Retain every
original exit and cleanup assertion. Neither change alters production.

The restart fixture created its simulated endpoint before the server
started, which now represents a conflicting endpoint. Publish it from
the simulated server start. All six restart assertions remain unchanged.

## Local 0.8.103

The CLI printer is part of the runtime. Before changing it, advance
the expected current version in test_runtime_release, test_s47d_claude
and test_upd0888_older_install_bytecode from 0.8.102 to 0.8.103.
The required release suffix grows from ten to eleven entries in each.
Keep the full earlier suffix and explicitly pin the previous digest
as different from the current one. In test_s47d_claude the current
digest lookup follows the new version. The current store floor in
test_b4t_takeover_store and test_b4t_native_p69 advances from 0.8.102
to 0.8.103. All previous store refusal expectations remain.
