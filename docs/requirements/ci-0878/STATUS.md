# CI 0.8.78 fixes - status (branch fix/ci-py314 from 3fc4cca3)

Source: reviews/ci-0878/ROOT-CAUSES.md (CI run 47034712517). Done, committed, not pushed; CI must confirm.

- PY-MIN (owner 2026-12-03): requires-python >=3.14 (both pyproject files, ruff target py314), every workflow python-version 3.14, wizard refusal
  text, e2e_support trusted-python probe, README/docs/CHANGELOG. Tests: test_setup_w13_starts (2 new PY-MIN tests; red before the change).
- RC2 (test_host_commands#1, RecursionError path): moot on 3.14 (json parses the 2000-deep manifest, the bytecode answer is given); module passes unchanged.
- RC3 (S17c 2 s): see assertions.md 2.
- RC5a (container_machine_wiring): the XDG_RUNTIME_DIR in the log was incidental. Real cause: the test's last line depends on the real
  sys.platform (container_launch.runtime_on); Linux gives an unbound runtime and the fake podman path makes watchdog_config answer. Red: run with
  container_launch.sys patched to linux; green after the fix (assertions.md 3).
- RC5b (test_workspace S21_5a 'Project staging is full'): NOT FIXED, product decision needed. workspace._staging_admission adds `info.st_size`
  of every entry including DIRECTORIES. A prepared workspace has 13 directories: ~1.7 KB on macOS APFS, 13 x 4096 = 53 KB on Linux ext4/overlay.
  The tests' byte caps (70_000, 110_000) are calibrated to macOS, so a second workspace overflows on Linux. Fix options: count regular-file
  bytes only (product change: new version and runtime digest, since 0.8.78 is installed) or scale the caps in the tests. Not confirmed on Linux.
- RC4 (linux-limits): not changed (S29a is deferred to the end of the phases, decision 477). Why it fails: S20 container_runtime.reviewed_recipe()['output_image']
  is null, so every start is refused with 'image not reviewed yet' and the probe image python:3.12-slim can never start; the script predates the gate.
- RC1 (~43 setup units): cause proven by simulation. The direct driver (tests/wizard_direct_driver.py) runs the wizard and installer IN the test process.
  On CI the toolcache Python is not in a trusted install folder, so TRUSTED_PY (the interpreter the subprocess steps use, e.g. prepare-bytecode)
  is a different file/version than the test process. A project's verified bytecode cache is bound to one interpreter identity
  (bytecode_runtime.interpreter_key/_identity and the magic number), so the in-process inventory (host_commands.installed_bytecode_files, which
  returns set() on any error) cannot read a cache built under the other interpreter; the cache files then count as extra files
  (attest.check_project_runtime) and as ignored files (effects.git_ignored -> step 4). On macOS both interpreters are the same file, so it passed.
  Simulate on a Mac: docs/requirements/ci-0878/sim_foreign_interpreter.py (run from tests/ with SIM_LINUX=1: python -B <script> test_setup_straight_b.SetupStraightTests.test_S4_2_set_up_asks_only_the_owners_choices_and_installs_everything) patched bytecode_runtime._identity -> test_setup_straight_b ... red (FAIL 4/5/6 as in the CI
  screens); with the driver fix green. Fix: when foreign_interpreter(), the driver runs the installer/owner tool as processes under TRUSTED_PY and answers
  installed_bytecode_files through TRUSTED_PY. Command: run tests/test_setup_straight_b.py::...test_S4_2_set_up_asks_only_the_owners_choices_and_installs_everything with
  foreign_interpreter patched to True and bytecode_runtime._identity altered.
  CI must confirm: with this fix the integration shards 2-6 setup units pass; if they still fail the next log shows which interpreter built the cache.
