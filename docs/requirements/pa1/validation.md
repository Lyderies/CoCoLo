# Phase A1 validation

Commands use ~/Code/temp/cocolo-tfvenv/bin/python -B, named modules only,
COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=<scratch> root unittest commands additionally
use PYTHONPATH=scripts:tests. Each named module ran sequentially.

Direct green: test_test_framework 38 tests / 0.966 s (later 1.025 s); guards 50 / 23.935 s;
integration 14 / 2.848 s; codex tests.test_s13_budgets 11 / 5.108 s.
Additional framework review, r2, r3 and generator tests are recorded in named-checks.json
and their individual logs. Affected's initial snapshot there precedes the synthetic
healthy-memory fixture fix; test_test_framework_affected.log records its green rerun.

Existing test_e2e_process_cleanup: 26 tests / 28.066 s, 25 pass, one blocked by the
sandbox denying /bin/ps execution. No assertions changed or disabled. Native rerun:
PYTHONPATH=scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest test_e2e_process_cleanup

Real new custody tests passed on macOS: setsid child, double-fork child, unrelated child
survives, birth-identity mismatch refuses signalling; actual runner also stops and records
an unregistered detached child after its unit. Linux uses /proc; macOS uses libproc and
KERN_PROCARGS2 with kernel birth identities from existing e2e_processes.identity.
A macOS exiting-process EIO race seen during the guard run was handled as an unavailable
argument/environment image (no ownership inferred); the guard rerun passed.

Root framework's initial /usr/bin/time -l wrapper returned 1 because time itself queried
the sandbox-denied kern.clockrate. The test process passed; it was rerun directly, green.
RSS telemetry uses getrusage instead: named processes peaked at 171147264 bytes (163 MiB);
recorded worker peaks were 44–138 MiB. The default reservation is 1024 MiB with headroom.

Final runner: 139 tests / 35.114 worker seconds; metadata_errors=[], process_leaks=[],
failed_units=[] (runner-summary.json). Additional final generator check: 5 / 6.999 s.
Final affected attempt (--jobs 4 --affected 601207c0) failed admission before launching
workers because the sandbox denies swap telemetry; no CI override used.
Final ruff check . and git diff --check clean. Final environment scan found zero marked
or pa1 processes; final assertion comparison: 37 added, zero changed/removed/deleted.
