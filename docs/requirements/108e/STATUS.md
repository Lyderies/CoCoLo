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
  golive_activation, s47d_claude/runtime_release digest pins; 0.8.108 digest re-pinned in runtime-releases.json (35d25c1e...).
- Pre-existing, not mine: test_s26_container_dispatch test_r1_production_launcher_call_never_passes_explicit_settings fails on
  REVIEWED_COMPUTED_ACCESS (linux_limits_check.py / setup_wizard files, none touched here).
- Linux statx path is unit-tested with a fake libc only (no Linux machine here); CI Linux is the live proof.
- D1732 fix round 1 (security review MEDs), all RED then GREEN in ReusedInodeTests:
  - MED-1: `_same_lock` counts only a strictly LATER creation time as replacement proof (`now <= then` = same); test
    test_a_backdated_creation_time_is_not_proof_of_replacement (real os.utime backdate on macOS, plus forced earlier/equal).
  - MED-2: `_statx_birth(target, info)` verifies statx stx_ino/stx_dev against the checked lstat/fstat result, else None;
    tests ..._of_another_object_than_the_checked_one_is_refused and ..._open_descriptor_uses_empty_path_and_checks_identity.
  - MED-3: ImportError caught in `_statx_birth` (no ctypes = unknown birth = fail closed); test_a_python_without_ctypes_fails_closed...
  - No accepted assertion changed. 0.8.108 digest re-pinned again if the runtime digest moved (see runtime-releases.json).
- D1737 fix round 2 (Codex verifier HOLD), RED then GREEN in ReusedInodeTests:
  - MED-1: `_birth` returns a creation time only on Linux (statx); macOS/BSD st_birthtime is mutable (setattrlist), so off Linux
    (device, inode) alone decides. Test test_a_raised_creation_time_off_linux_keeps_the_step_and_refusal,
    test_creation_time_comes_from_statx_only_on_linux.
  - MED-new: statx requests STATX_INO|STATX_BTIME (0x900) and requires both returned bits; test
    test_statx_without_the_inode_validity_bit_is_refused.
  - Changed own D1730/D1732 tests (none accepted): ReusedInodeTests gets a setUp that stands in for Linux birth evidence
    (patches _birth with st_birthtime) so the replacement tests still run on macOS; the statx fakes now advertise 0x900 and the
    expected want mask is 0x900 (was 0x800); fake_statx gained an INO-missing case. No accepted assertion changed.
