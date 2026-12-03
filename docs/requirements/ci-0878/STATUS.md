# CI 0.8.78 fixes - status (branch fix/ci-py314 from 3fc4cca3)

Source: reviews/ci-0878/ROOT-CAUSES.md (CI run 47034712517). Done, committed, not pushed; CI must confirm.

- PY-MIN (owner 2026-12-03): requires-python >=3.14 (both pyproject files, ruff target py314), every workflow python-version 3.14, wizard refusal
  text, e2e_support trusted-python probe, README/docs/CHANGELOG. Tests: test_setup_w13_starts (2 new PY-MIN tests; red before the change).
- RC2 (test_host_commands#1, RecursionError path): moot on 3.14 (json parses the 2000-deep manifest, the bytecode answer is given); module passes unchanged.
- RC3 (S17c 2 s): see assertions.md 2.
- RC5a (container_machine_wiring): the XDG_RUNTIME_DIR in the log was incidental. Real cause: the test's last line depends on the real
  sys.platform (container_launch.runtime_on); Linux gives an unbound runtime and the fake podman path makes watchdog_config answer. Red: run with
  container_launch.sys patched to linux; green after the fix (assertions.md 3).
- RC5b (test_workspace S21_5a 'Project staging is full'): FIXED in the product (round 2). workspace._staging_admission added `info.st_size` of every
  entry including directories (13 per workspace: ~1.7 KB on APFS, 53 KB on Linux ext4). Now only regular files add bytes (S21-5a says "aggregate
  logical bytes"). Symlinks and other entry kinds are still refused outright ('unsafe staging entry'), and the wrapper-count cap (8) is unchanged;
  builder-created directories are bounded by the snapshot's file-count and depth limits at build time; retained scans (leftovers, later additions) rely on the preparation deadline, and there is NO descendant-count cap (none was added; add one if a directory-count guarantee is wanted). Hard links count per pathname, sparse files by logical size. Red/green test:
  test_S21_5a_directory_sizes_of_the_filesystem_never_count_as_bytes (os.stat patched to report 4096-byte directories). Existing caps unchanged.
  VERSION and runtime digest NOT bumped (batch step later): test_runtime_release is expected to fail until then.
- RC4 (linux-limits): not changed (S29a is deferred to the end of the phases, decision 477). Why it fails: S20 container_runtime.reviewed_recipe()['output_image']
  is null, so every start is refused with 'image not reviewed yet' and the probe image python:3.12-slim can never start; the script predates the gate.
- RC1 (~43 setup units): cause proven by simulation. The direct driver (tests/wizard_direct_driver.py) runs the wizard and installer IN the test process.
  On CI the toolcache Python is not in a trusted install folder, so TRUSTED_PY (the interpreter the subprocess steps use, e.g. prepare-bytecode)
  is a different file/version than the test process. A project's verified bytecode cache is bound to one interpreter identity
  (bytecode_runtime.interpreter_key/_identity and the magic number), so the in-process inventory (host_commands.installed_bytecode_files, which
  returns set() on any error) cannot read a cache built under the other interpreter; the cache files then count as extra files
  (attest.check_project_runtime) and as ignored files (effects.git_ignored -> step 4). On macOS both interpreters are the same file, so it passed.
  Simulation replaced by the committed test (see round 2 below).
  screens); with the driver fix green. Fix: when foreign_interpreter(), the driver runs the installer/owner tool as processes under TRUSTED_PY and answers
  installed_bytecode_files through TRUSTED_PY. Command: run tests/test_setup_straight_b.py::...test_S4_2_set_up_asks_only_the_owners_choices_and_installs_everything with
  foreign_interpreter patched to True and bytecode_runtime._identity altered.
  CI must confirm: with this fix the integration shards 2-6 setup units pass; if they still fail the next log shows which interpreter built the cache.

- linux-limits probe image python:3.12-slim (ci.yml and scripts/linux_limits_check.py usage): needs python:3.14-slim when S29a resumes.
- RC1 round 2: committed test tests/test_setup_foreign_interpreter.py (SETUP-FOREIGN-PY; registered in layers/stages/timings): red with the old
  tests/wizard_direct_driver.py (6.1 s, FAILED), green with the fix (7.7 s). Replaces the simulation script, which is removed.
  Product path: an owner cannot hit the mismatch. setup.sh `exec "$PY" ... setup-wizard.py` runs the wizard under the trusted interpreter, flow.python_argv
  starts every subprocess with that same self.py, and attest.trusted_python() is this process's own sys.executable realpath, so wizard, installer
  and bytecode inventory share one interpreter identity (a /usr/bin vs /usr/local/bin python is one file per run, never two). Only the test
  harness (in-process driver beside a different TRUSTED_PY) could mix them.

- Round 3 (Codex review): selectors in tests/test_setup_sh.py, tests/test_install.py and scripts/e2e_support.py need Python >=3.14 and prefer
  $COCOLO_TEST_PYTHON; ci.yml (unit, integration, full) copies the setup-python 3.14 prefix to /usr/local/cocolo-python (a trusted root) and sets it
  (location checks untouched; CI must confirm the copy runs). terminal-release.yml got setup-python 3.14; the w13 check requires a 3.14 pin in every
  workflow that runs Python. scripts/attest.py and scripts/install.py refuse an older Python before their bootstrap (red/green in w13_starts).
  setup.sh advice says 3.14. docs/requirements/s17c.md documents the 10 s exception.
