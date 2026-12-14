# D1745D: runner check authority retirement survives inode reuse (fix/108-int-d)

CI (Linux) failed tests.test_runner_check_authority AuthorityTests.test_E3_replacement_receipt_and_stale_pid_recovery:
runner_check_authority._unlink_receipt judged "same record file" by (device, inode) plus bytes, and Linux gives a freed
inode number to the replacement file. Same defect class as 108e (GL-ID-4R). Verdict: product defect.

- GL-RCA-1R: retire_protected_runner (and stale-PID recovery) never removes a replacement record file, even when the
  operating system gave it the receipt's (device, inode) and its bytes are identical. The receipt records the Linux statx
  birth (STATX_INO and STATX_BTIME, both mask bits, inode identity-checked). Both births known and different: keep the
  file (a replacement); known and equal: same file. Either unknown (no btime, other platforms): (device, inode, bytes)
  decide as before, consistent with 108e. Reason: a missing btime must not block a runner forever (O_EXCL registration
  would fail until the old record is removed by hand).
