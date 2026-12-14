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

- GL-RCA-2 (D1760 + fix round 1, after the security review): a replacement record with the SAME bytes (nonce included, as test_E3
  copies them) on a reused inode is never retired by the old receipt. Linux (ext4) gives a freed inode number to the next file,
  BSD file systems (UFS) can too, so (device, inode, bytes) alone cannot tell the replacement from the original on any platform.
  - Pin: registration opens a read-only descriptor (O_NOFOLLOW) to the temporary file's inode before writing and linking, and
    the Receipt holds it (`pin`) from registration through retirement and publication rollback. While it is open the kernel can
    neither free nor reuse that inode number, so a replacement can never carry the receipt's (device, inode); no timestamp (btime,
    ctime) is used, because equal timestamps prove nothing and not every platform or filesystem has an unsettable one.
  - Retirement (under the directory lock) removes the canonical name only when the current file's (device, inode) equal fstat of
    the pin AND (device, inode, bytes) equal the receipt's. Anything else keeps the file. The pin is closed on success, refusal,
    a missing record and every exception (try/finally), and by registration rollback; closing is idempotent, a receipt whose pin
    is closed is retired and does nothing (it can never remove a later record), and a collected receipt still releases its pin.
  - Receipts never cross a process boundary or outlive the process (the runner keeps its one receipt in memory). The descriptor
    is close-on-exec (os.open default) but is inherited across a bare fork until exec or close; CoCoLo's runtime has no fork-only
    child that holds a receipt: the only os.fork in the runtime is signature_process._require_fork_denial, a control child that
    calls os._exit(0) at once and never touches the authority (grep of the runtime: signature_process.py:98 `pid = os.fork()`). A receipt without a pin (a legacy record, or one read back under the lock for
    stale-PID recovery, used at once under the same lock) keeps the GL-RCA-1R rule.
  - The os.link EEXIST path (name already present) fails registration before publication: nothing is removed and the pin is
    closed. Stale-PID recovery is unchanged: only a record of ANOTHER incarnation of this PID is removed by the next
    registration; a record the retirement kept on doubt that is of the same live incarnation is refused by registration (the
    unchanged fail-closed rule), and such a record can no longer arise from the genuine registration, which retirement removes.
  - Accepted residual: a failed retirement (lock timeout, unlink or fsync exception) still closes the pin and keeps the genuine
    record; it is then removed only by stale-PID recovery after the runner exits and a later incarnation reuses the PID. A close
    error during registration rollback is attached as a note to the original failure and never masks it.
  - Cost: one descriptor per registered runner, held while it is registered.
  - Tests: test_GL_RCA_2_* use no timestamps: the real inode of a same-bytes replacement differs from the held one and survives,
    genuine retirement, closed descriptor (file-descriptor count) on success, refusal, exception and rollback, a retired receipt
    removes nothing later, and a kept stale-incarnation record is recovered by the next registration. They cannot reproduce Linux
    inode reuse on macOS; the accepted E3 test covers it on Linux CI.
  - Budget: eight real-helper tests (process starts) moved to test_runner_check_authority_native (six), _native_b (one) and
    _native_c (one) so each module is about 40 s locally (CI about 2.7x slower; the enforced limit is per module, 120 s);
    thresholds unchanged. The test bodies are unchanged except that `import subprocess` in released_host_package moved to module
    scope and the base class is now NativeEntryBase.
