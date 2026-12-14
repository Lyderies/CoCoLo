# D1730: login lock replacement survives inode reuse (fix/108-login-identity)

CI (Linux) failed test_golive_identity_markers SkippedMarkerTests.test_unreadable_bound_marker_keeps_login_refused_and_shows_step:139
because login_store._reconciled and _waits_for_owner treated a replaced lock as the same lock when the new file got the
noted (st_dev, st_ino) (Linux reuses freed inode numbers). Analysis: control repo reviews/040-108-inode-analysis-run-20261214-234208.

- GL-ID-4R: after the owner replaces (deletes and recreates) a skipped or unreadable login lock, status and reservation
  recognise the replacement even when the operating system gives it the same (device, inode). A lock that was NOT replaced
  (chmod, in-place truncation, permission recovery) keeps its step and the refusal. Fail closed when replacement cannot be
  proven (a note without a creation time, or a lock whose creation time cannot be read, behaves as before: same device and
  inode means same lock). Status still never opens a lock file; no environment bypass; ctime, mtime, size and mode are never
  used as proof. A creation time is replacement evidence ONLY where userspace cannot set it: Linux statx btime
  (requested with STATX_INO and STATX_BTIME; both returned mask bits are required before the inode or the birth is used,
  else unknown). On macOS and other platforms the creation time can be changed in place, so it is never evidence and
  (device, inode) alone decides. Later-only on Linux; unknown fails closed.
