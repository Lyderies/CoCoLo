# D1745D: runner check authority retirement survives inode reuse (fix/108-int-d)

CI (Linux) failed tests.test_runner_check_authority AuthorityTests.test_E3_replacement_receipt_and_stale_pid_recovery:
runner_check_authority._unlink_receipt judged "same record file" by (device, inode) plus bytes, and Linux gives a freed
inode number to the replacement file. Same defect class as 108e (GL-ID-4R). Verdict: product defect.

- GL-RCA-1R (D1749 + D1753, after two reviews): retire_protected_runner and stale-PID recovery never remove a replacement
  record file, whatever the platform and even if the replacement reused the receipt's (device, inode).
  - Nonce: every registration writes a fresh random nonce (secrets.token_hex(16)) into the record, so a replacement never
    has the same bytes; removal requires (device, inode, bytes) to match; no creation time is used.
  - One lock: the private (0700, verified) authority directory is flocked; registration, retirement and stale-PID recovery
    each hold it for their whole check-and-act (writers wait up to 10 s, readers refuse when busy). No rename-away
    quarantine: the canonical name always resolves to the live record.
  - Registration writes the complete record to a private `.register-*` file, fsyncs, then os.link()s it to the canonical
    name (fails if the name exists) and unlinks the temporary; no half-written record is ever visible. An abrupt termination before the link leaves no
    canonical record but can leave a private `.register-*` file; one after the link can leave a complete canonical record
    (recovered as a stale PID record). Registration requires hard-link support. Any failure after the link (directory
    fsync, close, temporary unlink) rolls back under the lock: the canonical name is removed only while it still matches the
    published (device, inode, bytes), a mismatching replacement is preserved, the directory is synced, and the original
    error is re-raised with cleanup failures noted; a canonical record with a stray second link is never returned.
  - Legacy residual weakness (accepted): a record from an earlier build (no nonce) is retired by (device, inode, bytes)
    alone, under the same lock, so an identical-bytes legacy replacement on a reused inode cannot be told apart.
  - Assumptions: all writers cooperate through the directory lock (an advisory lock cannot exclude an uncooperative
    same-UID process, which could also hold it as a denial of service: readers then refuse at once, writers refuse after
    10 s, before any mutation). flock on a directory descriptor and hard links need a supported local filesystem (not
    NFS variants that demand a writable lock descriptor).
