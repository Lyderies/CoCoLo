# 108e STATUS (fix/108-login-identity, D1730)
- Step 1 (real lifecycle): see report; reserve's fresh-creation proof (login_store reserve, fresh branch) only covers a lock that
  reserve itself creates; an owner-made replacement is opened as non-fresh, so _waits_for_owner decides, and it matched on
  (dev, inode) alone. Status (_reconciled) never reaches reserve at all.
- Plan: note gains `birth` (file creation time, ns): st_birthtime on macOS/BSD, statx(STATX_BTIME) via ctypes on Linux, read
  from lstat/fstat without opening the lock. Replacement = different (dev, inode) OR both births known and different.
  Legacy notes (no birth) and unreadable birth fail closed.
- State: requirement written; tests next.
- DONE (commit "D1730 GL-ID-4R"): RED then GREEN in tests.test_golive_identity_markers.ReusedInodeTests (status and reservation
  tests RED before the change; chmod/truncation and legacy-note tests are guards that stay green; statx decode test added).
- Implementation: login_store.py `_birth`/`_statx_birth`/`_same_lock`, used by `_waits_for_owner`, `_reconciled`, `_note_skipped`;
  note field `birth` (ns or None); legacy notes (no `birth`) read as birth None = fail closed.
- Stored note shape changed: modules run = every test reading login-locks/notes (28 modules, 815 tests) + lifetime_cap_guard,
  golive_activation, s47d_claude/runtime_release digest pins; 0.8.108 digest re-pinned in runtime-releases.json (7c8c3333...).
- Pre-existing, not mine: test_s26_container_dispatch test_r1_production_launcher_call_never_passes_explicit_settings fails on
  REVIEWED_COMPUTED_ACCESS (linux_limits_check.py / setup_wizard files, none touched here).
- Linux statx path is unit-tested with a fake libc only (no Linux machine here); CI Linux is the live proof.
