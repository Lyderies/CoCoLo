# F2d — GL-ID-4 activation blockers

Authority: accepted-dark D1878 and the F2d brief; incoming H-G4F2-1..5.
Runner stays OFF. Synthetic state only; no credentials, engine, commits or installs.

GL-ID-4: a login whose writer marker cannot be recovered shows a plain owner
reconciliation step and is never guessed away.

- H-G4F2-1/2/4: every recovery skip, including open/fstat, pread, fchmod,
  ftruncate and truncate-success/fsync-failure, retains visible durable refusal
  when the explanatory note cannot be written. Use a separate create-exclusive
  refusal record in login-locks, independent of the failed lock operation.
  Status, reservation and recovery recognize it even after chmod, truncation,
  lock replacement or removal. Only explicit owner removal reconciles the record.
- H-G4F2-3: after acquiring flock, reservation and recovery re-read current
  metadata, flags and refusal records before clearing a marker or returning a lease;
  recovery also refreshes the notes under flock.
  Deterministic interleavings cover an earlier recovery flagging while another
  recovery or reservation has inspected but has not acquired the lock.
- H-G4F2-5: normalizing permissions on the same inode never forgets an unnoted
  refusal. The actual backup/restore path preserves refusal or safely refuses it.
  Document macOS/Linux sticky-bit behaviour; correctness must not require sticky.

Merge bar: red tests before product edits, named required suites via the control
repository tools/run-tests.sh, catalogue and metadata checks, lint, and exact
assertion accounting. Sandbox-specific failures remain explicit native hand-offs.
