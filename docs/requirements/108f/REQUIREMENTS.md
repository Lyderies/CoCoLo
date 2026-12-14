# D1745D: runner check authority retirement survives inode reuse (fix/108-int-d)

CI (Linux) failed tests.test_runner_check_authority AuthorityTests.test_E3_replacement_receipt_and_stale_pid_recovery:
runner_check_authority._unlink_receipt judged "same record file" by (device, inode) plus bytes, and Linux gives a freed
inode number to the replacement file. Same defect class as 108e (GL-ID-4R). Verdict: product defect.

- GL-RCA-1R: retire_protected_runner (and stale-PID recovery) never removes a replacement record file, even when the
  operating system gave it the receipt's (device, inode) and its bytes are identical. Where userspace cannot set a creation
  time (Linux statx btime, requested with STATX_INO and STATX_BTIME, both mask bits and the inode identity-checked) the
  receipt records the birth and removal needs both births known and equal; unknown or different means keep the file (fail
  closed). On other platforms (device, inode, bytes) decide as before; the creation time is never evidence there.
