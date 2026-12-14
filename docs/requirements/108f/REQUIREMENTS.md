# D1745D: runner check authority retirement survives inode reuse (fix/108-int-d)

CI (Linux) failed tests.test_runner_check_authority AuthorityTests.test_E3_replacement_receipt_and_stale_pid_recovery:
runner_check_authority._unlink_receipt judged "same record file" by (device, inode) plus bytes, and Linux gives a freed
inode number to the replacement file. Same defect class as 108e (GL-ID-4R). Verdict: product defect.

- GL-RCA-1R (D1749, replaces the birth-time design after the security review HOLD): retire_protected_runner and stale-PID
  recovery never remove a replacement record file, whatever the platform and even if the replacement reused the receipt's
  (device, inode). Every registration writes a fresh random nonce (secrets.token_hex(16)) into the record, so a replacement
  never has the same bytes; removal requires (device, inode, bytes) to match, with no creation time involved (none is
  needed, so a missing or coarse btime can neither block a runner nor misjudge a file). The check cannot race: the name
  is first renamed to a private quarantine name in the same directory, the renamed file is verified, then unlinked; if it
  does not match it is linked back (and left quarantined, never destroyed, if a newer record already owns the name).
  A record written by an earlier build (no nonce) stays readable and retirable by the same (device, inode, bytes) rule.
