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
